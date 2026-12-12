const SAMPLE_SECONDS = 5;
const MAX_WINDOWS = 18;

export function sampleThroughput(previous, snapshot, completed) {
  const { scenario, run_id: runId, sim_time: time } = snapshot;
  const mode = snapshot.control.control_mode ?? snapshot.control.v2v_enabled;
  if (!previous || previous.scenario !== scenario || previous.runId !== runId
    || previous.mode !== mode || time < previous.time || completed < previous.completed) {
    return { scenario, runId, mode, time, completed, windows: [] };
  }

  const elapsed = time - previous.time;
  if (elapsed < SAMPLE_SECONDS) return previous;

  const window = { start: previous.time, end: time, rate: 60 * (completed - previous.completed) / elapsed };
  return {
    scenario, runId, mode, time, completed,
    windows: [...previous.windows.slice(-(MAX_WINDOWS - 1)), window],
  };
}
