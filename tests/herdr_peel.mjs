import { innerToolCall } from '../ai/herdr/app/mods/_lib/board_data.js';

export function peel(cmd, args) {
  let inner = innerToolCall(cmd, args);
  const dash = inner.args.indexOf('--');
  if (dash >= 0 && dash + 1 < inner.args.length) {
    const launched = innerToolCall(inner.args[dash + 1], inner.args.slice(dash + 2));
    inner = {
      cmd: inner.cmd,
      args: [...inner.args.slice(0, dash + 1), launched.cmd, ...launched.args],
    };
  }
  return inner;
}
