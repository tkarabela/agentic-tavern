import { expect, test } from "vitest";

import type { CommandInfo } from "@/api/types";

import { isCommand, matchingCommands } from "./commands";

const COMMANDS: CommandInfo[] = [
  { name: "close-chapter", arg: "", help: "End the chapter here." },
  { name: "add-character", arg: "<description>", help: "Invent a person." },
];

test("a line starting with one slash is a command, with two a turn (TASK-116.1)", () => {
  expect(isCommand("/close-chapter")).toBe(true);
  expect(isCommand("  /add-character Vera")).toBe(true);
  expect(isCommand("//shrug")).toBe(false);
  expect(isCommand("I say /hi")).toBe(false);
});

test("the commands are offered while the first word is typed", () => {
  const names = (text: string) => matchingCommands(COMMANDS, text).map((c) => c.name);
  expect(names("/")).toEqual(["close-chapter", "add-character"]);
  expect(names("/ad")).toEqual(["add-character"]);
  expect(names("/close-chapter")).toEqual([]); // typed in full
  expect(names("/add-character Vera")).toEqual([]); // the argument is being typed
  expect(names("hello")).toEqual([]);
  expect(names("//")).toEqual([]);
});
