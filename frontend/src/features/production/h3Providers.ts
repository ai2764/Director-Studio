import type { Shot } from "../../shared/api/types";
import type { H3Provider, H3ProviderStatus } from "./api";

export const H3_PROVIDER_LABELS: Record<H3Provider, string> = {
  local: "Local · ComfyUI",
  minimax: "MiniMax · Official API",
  tela: "Tela",
};

export function initialH3Provider(status: H3ProviderStatus): H3Provider {
  if (status.default_provider === "minimax" && !status.minimax_configured) return "local";
  if (status.default_provider === "tela" && !status.tela_configured && !status.tela_motion_configured) return "local";
  return status.default_provider;
}

export function telaShotIssue(shot: Shot | null, status: H3ProviderStatus | null): string | null {
  const withContext = shot?.video_context && shot.video_context.mode !== "off";
  if (withContext && !status?.tela_motion_configured) return "Tela Motion Context needs a configured motion endpoint.";
  if (!withContext && !status?.tela_configured) return "Standalone Tela generation needs a configured Tela endpoint.";
  if (shot?.voice_refs?.length) {
    return "To keep your voice references, switch Provider to ComfyUI and use an H3 workflow with audio inputs. Tela generates its own audio.";
  }
  if (shot?.source_audio_path) {
    return "Tela generates its own audio. Remove locked source audio to use Tela.";
  }
  return null;
}
