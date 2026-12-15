const SAMPLE_SECONDS = 5;
const MAX_WINDOWS = 18;

export function sampleThroughput(previous, snapshot, completed) {
  const { scenario, run_id: runId, sim_time: time } = snapshot;
  const merges = snapshot.metrics?.merges ?? 0;
  const mergeDelaySum = snapshot.metrics?.merge_delay_sum ?? 0;
  const mode = snapshot.control.control_mode ?? (snapshot.control.learned_merge ? 'ppo' : snapshot.control.v2v_enabled);
  if (!previous || previous.scenario !== scenario || previous.runId !== runId
    || previous.mode !== mode || time < previous.time || completed < previous.completed) {
    return { scenario, runId, mode, time, completed, merges, mergeDelaySum, windows: [] };
  }

  const elapsed = time - previous.time;
  if (elapsed < SAMPLE_SECONDS) return previous;

  const backlog = scenario === 'highway'
    ? snapshot.vehicles.filter(vehicle => vehicle.lane === 'ramp').length
    : Object.values(snapshot.intersection.waiting_counts).reduce((total, count) => total + count, 0);
  const completedMerges = merges - previous.merges;
  const window = {
    start: previous.time, end: time, rate: 60 * (completed - previous.completed) / elapsed, backlog,
    mergeDelay: completedMerges > 0 ? (mergeDelaySum - previous.mergeDelaySum) / completedMerges : null,
  };
  return {
    scenario, runId, mode, time, completed, merges, mergeDelaySum,
    windows: [...previous.windows.slice(-(MAX_WINDOWS - 1)), window],
  };
}
