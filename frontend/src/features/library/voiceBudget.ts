import type { ShotVoiceRef } from "../../shared/api/types";
import type { LibraryAsset } from "./api";

export function voiceBudget(refs: ShotVoiceRef[], assets: LibraryAsset[], extra?: LibraryAsset) {
  const selected = refs.map(ref => assets.find(item => item.id === ref.asset_id));
  if (extra) selected.push(extra);
  let seconds = 0;
  for (const asset of selected) {
    const duration = Number(asset?.meta.duration_s);
    // Missing metadata is left to the server to validate.
    if (!Number.isFinite(duration) || duration <= 0) return { over: false, text: "15 seconds total across all voices." };
    seconds += duration;
  }
  const over = seconds > 15;
  const text = `${Number(seconds.toFixed(3))} / 15 seconds`;
  return { over, text: over ? `${text}. Choose a shorter clip or remove a voice.` : text };
}
