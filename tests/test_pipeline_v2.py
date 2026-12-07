import numpy as np
import pytest

from engine.pipeline_v2 import chunking, preflight
from engine.pipeline_v2.jobs import DownloadIntegrityError, Job, JobManager, JobError, _check_download_integrity


# --- chunking.plan_boundaries -------------------------------------------------

def test_plan_boundaries_short_audio_needs_no_chunking():
    assert chunking.plan_boundaries(total_samples=16000 * 60, target_chunk_seconds=300) == []


def test_plan_boundaries_without_samples_is_fixed_length():
    total = 16000 * 700  # ~11.6 minutes
    cuts = chunking.plan_boundaries(total, target_chunk_seconds=300)
    assert cuts == [16000 * 300, 16000 * 600]


def test_plan_boundaries_snaps_to_quietest_point():
    rate = chunking.SAMPLE_RATE
    total = rate * 20
    samples = np.full(total, 1000, dtype=np.int16)
    quiet_center = rate * 10
    samples[quiet_center - 400 : quiet_center + 400] = 0  # a silent dip near the ideal cut

    cuts = chunking.plan_boundaries(total, target_chunk_seconds=10, samples=samples, search_window_seconds=2.0)
    assert len(cuts) == 1
    assert abs(cuts[0] - quiet_center) <= 400


def test_chunk_audio_covers_whole_signal_with_no_gaps(tmp_path):
    rate = chunking.SAMPLE_RATE
    samples = (np.random.default_rng(0).integers(-1000, 1000, size=rate * 20)).astype(np.int16)
    src = tmp_path / "src.wav"
    chunking._write_wav(samples, src)

    chunks = chunking.chunk_audio(src, tmp_path / "chunks", target_chunk_seconds=7)
    assert chunks[0].start == 0.0
    assert chunks[-1].end == pytest.approx(20.0, abs=0.01)
    for a, b in zip(chunks, chunks[1:]):
        assert a.end == b.start
        assert b.path.exists()


# --- preflight -----------------------------------------------------------------

def test_plan_captions_is_trivial():
    plan = preflight.plan_captions()
    assert plan.engine == "captions"
    assert plan.chunk_count == 1


def test_plan_whisper_cpp_short_video_is_one_chunk():
    plan = preflight.plan_whisper_cpp(duration_seconds=60, cpu_count=8)
    assert plan.chunk_count == 1
    assert plan.workers == 1


def test_plan_whisper_cpp_long_video_chunks_and_parallelizes():
    plan = preflight.plan_whisper_cpp(duration_seconds=3606, cpu_count=8)
    assert plan.chunk_count == 13  # ceil(3606 / 300)
    # Capped at DEFAULT_MAX_WORKERS, not cpu_count - 1: Metal GPU contention is the
    # measured bottleneck here, not CPU cores — see preflight.py's module docstring.
    assert plan.workers == preflight.DEFAULT_MAX_WORKERS
    assert plan.estimated_seconds < 3606 / preflight.ASSUMED_REALTIME_FACTOR


def test_plan_whisper_cpp_respects_max_workers_cap():
    plan = preflight.plan_whisper_cpp(duration_seconds=3606, cpu_count=8, max_workers=2)
    assert plan.workers == 2


# --- jobs.JobManager state machine ---------------------------------------------

@pytest.fixture
def job_manager(tmp_path, monkeypatch):
    monkeypatch.setattr("engine.pipeline_v2.jobs.JOBS_DIR", tmp_path / "jobs")
    return JobManager()


def _idle_job(tmp_path, monkeypatch) -> Job:
    """A Job with no background thread — enough to exercise state transitions
    without actually downloading/transcribing anything."""
    monkeypatch.setattr("engine.pipeline_v2.jobs.JOBS_DIR", tmp_path / "jobs")
    job = Job("testjob", {"url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ"})
    return job


def test_resume_rejects_done_job(tmp_path, monkeypatch):
    monkeypatch.setattr("engine.pipeline_v2.jobs.JOBS_DIR", tmp_path / "jobs")
    manager = JobManager()
    job = _idle_job(tmp_path, monkeypatch)
    manager._jobs[job.job_id] = job
    job.state = "done"
    job._save()
    with pytest.raises(JobError):
        manager.resume(job.job_id)


def test_restart_creates_a_new_job_id_with_same_params(tmp_path, monkeypatch):
    monkeypatch.setattr("engine.pipeline_v2.jobs.JOBS_DIR", tmp_path / "jobs")
    manager = JobManager()
    job = _idle_job(tmp_path, monkeypatch)
    manager._jobs[job.job_id] = job
    job.state = "error"
    job._save()

    new_job = manager.restart(job.job_id)
    assert new_job.job_id != job.job_id
    assert new_job.params["url"] == job.params["url"]


def test_pause_then_cancel_both_settable(tmp_path, monkeypatch):
    monkeypatch.setattr("engine.pipeline_v2.jobs.JOBS_DIR", tmp_path / "jobs")
    job = _idle_job(tmp_path, monkeypatch)
    assert not job.pause_event.is_set()
    job.pause_event.set()
    assert job.pause_event.is_set()
    job.cancel_event.set()
    assert job.cancel_event.is_set()


def test_job_manifest_roundtrips_through_load(tmp_path, monkeypatch):
    monkeypatch.setattr("engine.pipeline_v2.jobs.JOBS_DIR", tmp_path / "jobs")
    job = _idle_job(tmp_path, monkeypatch)
    job.plan = preflight.plan_whisper_cpp(duration_seconds=600, cpu_count=8)
    job.chunks = [{"index": 0, "start": 0.0, "end": 300.0, "status": "done", "error": None}]
    job._save()

    reloaded = Job.load(job.job_id)
    assert reloaded.plan.chunk_count == job.plan.chunk_count
    assert reloaded.chunks == job.chunks


# --- download integrity check ---------------------------------------------------

def _wav_of_duration(path, seconds, rate=chunking.SAMPLE_RATE):
    samples = np.zeros(int(seconds * rate), dtype=np.int16)
    chunking._write_wav(samples, path)


def test_integrity_check_passes_when_duration_matches(tmp_path, monkeypatch):
    monkeypatch.setattr("engine.pipeline_v2.jobs.JOBS_DIR", tmp_path / "jobs")
    job = _idle_job(tmp_path, monkeypatch)
    job.video_meta = {"duration": 600}
    wav = tmp_path / "audio.wav"
    _wav_of_duration(wav, 600)

    _check_download_integrity(job, wav)  # must not raise
    assert wav.exists()


def test_integrity_check_raises_and_deletes_file_on_truncation(tmp_path, monkeypatch):
    monkeypatch.setattr("engine.pipeline_v2.jobs.JOBS_DIR", tmp_path / "jobs")
    job = _idle_job(tmp_path, monkeypatch)
    job.video_meta = {"duration": 3606}
    wav = tmp_path / "audio.wav"
    _wav_of_duration(wav, 769)

    with pytest.raises(DownloadIntegrityError):
        _check_download_integrity(job, wav)
    assert not wav.exists()  # cleaned up so a plain Resume re-downloads instead of looping


def test_integrity_check_skips_when_no_expected_duration(tmp_path, monkeypatch):
    monkeypatch.setattr("engine.pipeline_v2.jobs.JOBS_DIR", tmp_path / "jobs")
    job = _idle_job(tmp_path, monkeypatch)
    job.video_meta = {}
    wav = tmp_path / "audio.wav"
    _wav_of_duration(wav, 5)

    _check_download_integrity(job, wav)  # nothing to compare against -> no-op
    assert wav.exists()
