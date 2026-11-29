import { describe, expect, it } from "vitest";
import {
  configOf,
  describeChange,
  draftOf,
  emptyDraft,
  fieldWord,
  levelKey,
  levelTitle,
  levelsFor,
  showValue,
  sourceWord,
} from "../src/studio";

describe("studio words", () => {
  it("says where a value comes from, and passes an unknown source through", () => {
    expect(sourceWord("category")).toBe("The category");
    expect(sourceWord("somewhere")).toBe("somewhere");
    expect(fieldWord("temperature")).toBe("Temperature");
    expect(fieldWord("other")).toBe("other");
    expect(levelTitle("pentest")).toBe("One pentest");
  });

  it("shows values in words", () => {
    expect(showValue(null)).toBe("Not set");
    expect(showValue(undefined)).toBe("Not set");
    expect(showValue("")).toBe("Not set");
    expect(showValue(true)).toBe("Yes");
    expect(showValue(false)).toBe("No");
    expect(showValue([])).toBe("None");
    expect(showValue(["a", "b"])).toBe("a, b");
    expect(showValue({ a: 1 })).toBe('{"a":1}');
    expect(showValue(0.4)).toBe("0.4");
    expect(showValue("x")).toBe("x");
  });

  it("describes a change", () => {
    expect(describeChange({ field: "steps_per_test", before: 12, after: 6 })).toBe(
      "Steps for the test: 12 → 6",
    );
  });
});

describe("the editor's draft", () => {
  it("turns a setting into a draft and back", () => {
    const set = {
      prompt_addition: "Be brief.",
      tools: ["c.nmap"],
      steps_per_test: 5,
      tokens_per_test: 5000,
      seconds_per_test: 60,
      require_approval: true,
      model_ref: "m-1",
      temperature: 0.2,
    };
    expect(draftOf(set)).toEqual(set);
    expect(configOf(draftOf(set))).toEqual(set);
  });

  it("leaves out whatever is not set", () => {
    expect(draftOf({})).toEqual(emptyDraft());
    expect(configOf(emptyDraft())).toEqual({});
    expect(configOf({ ...emptyDraft(), prompt_addition: "   " })).toEqual({});
    expect(draftOf({ tools: 5, steps_per_test: "x", model_ref: 3 })).toEqual(emptyDraft());
  });
});

describe("levels", () => {
  const test = { id: "T-1", kind: "test", category: "C-1" };
  const category = { id: "C-1", kind: "category", category: null };

  it("names the key of each level", () => {
    expect(levelKey("all", test, null)).toBe("*");
    expect(levelKey("category", test, null)).toBe("C-1");
    expect(levelKey("category", category, null)).toBe("C-1");
    expect(levelKey("test", test, null)).toBe("T-1");
    expect(levelKey("test", category, null)).toBeNull();
    expect(levelKey("pentest", test, "p-1")).toBe("p-1");
    expect(levelKey("pentest", test, null)).toBeNull();
  });

  it("offers the levels an agent can have set", () => {
    expect(levelsFor("test")).toEqual(["all", "category", "test", "pentest"]);
    expect(levelsFor("category")).toEqual(["all", "category", "pentest"]);
    expect(levelsFor("commander")).toEqual([]);
  });
});
