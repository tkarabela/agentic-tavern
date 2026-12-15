// TASK-116.1: the player's slash commands in a staged game. A line that starts with "/" (not "//") is a command,
// sent to the engine as one and never played as a turn; "//" sends a literal "/".
import type { CommandInfo } from "@/api/types";

/** The line is a command: it starts with "/" and not with "//". */
export function isCommand(text: string): boolean {
  const t = text.trim();
  return t.startsWith("/") && !t.startsWith("//");
}

/** The commands to offer while the line's first word, a "/" and part of a name, is being typed. */
export function matchingCommands(commands: readonly CommandInfo[], text: string): CommandInfo[] {
  const m = /^\/([\w-]*)$/.exec(text.trimStart());
  if (!m) return [];
  const typed = (m[1] ?? "").toLowerCase();
  return commands.filter((c) => c.name.startsWith(typed) && c.name !== typed);
}
