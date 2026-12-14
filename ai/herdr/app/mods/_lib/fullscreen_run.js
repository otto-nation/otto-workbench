/**
 * Owner of the PRs panel enter/exit full-screen sequence. Cannot be loaded by
 * node tests because it imports herdr.
 */
import { run, shared, setShared, layout, openOverlay, closeOverlay, checking } from "herdr";
import { enterPlan, exitSteps, escOverlaySpec, FS_ESC_OVERLAY_KEY } from "./fullscreen.js";

function closeEscOverlay() {
  const id = shared(FS_ESC_OVERLAY_KEY);
  if (id) {
    closeOverlay(id);
    setShared(FS_ESC_OVERLAY_KEY, null);
  }
}

export function enterFullscreen() {
  const plan = enterPlan(layout());
  if (plan.savedPx !== null) setShared("prs.panelPx", plan.savedPx);
  for (const step of plan.steps) run(step.command, step.args);
  closeEscOverlay();
  // herdr-app check has no window; an overlay there is a load error, not a key catcher.
  if (!checking()) setShared(FS_ESC_OVERLAY_KEY, openOverlay(escOverlaySpec()));
}

export function exitFullscreen() {
  closeEscOverlay();
  for (const step of exitSteps(shared("prs.panelPx"))) run(step.command, step.args);
  setShared("prs.panelPx", null);
}
