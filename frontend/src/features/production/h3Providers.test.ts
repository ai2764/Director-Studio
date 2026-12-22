import { expect, it } from "vitest";
import type { Shot } from "../../shared/api/types";
import type { H3ProviderStatus } from "./api";
import { telaShotIssue } from "./h3Providers";

const status = { tela_configured: true, tela_motion_configured: true } as H3ProviderStatus;

it.each(["off", "previous_shot"])("keeps a route to voice references with context %s", mode => {
  const shot = { video_context: { mode }, voice_refs: [{ asset_id: "voice" }] } as Shot;
  expect(telaShotIssue(shot, status)).toContain("ComfyUI");
  expect(telaShotIssue({ ...shot, voice_refs: [] }, status)).toBeNull();
  expect(telaShotIssue({ ...shot, voice_refs: [], source_audio_path: "source.wav" }, status))
    .toContain("locked source audio");
});
