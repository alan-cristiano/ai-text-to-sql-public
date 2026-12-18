import { describe, expect, it } from "vitest";

import { getSessionId, SESSION_STORAGE_KEY } from "./session";

const UUID_A = "11111111-1111-4111-8111-111111111111";
const UUID_B = "22222222-2222-4222-8222-222222222222";

function fakeStorage(initial: Record<string, string> = {}) {
  const data = new Map(Object.entries(initial));
  return {
    getItem: (key: string) => data.get(key) ?? null,
    setItem: (key: string, value: string) => {
      data.set(key, value);
    },
  };
}

describe("getSessionId", () => {
  it("gera um UUID e guarda no storage quando não há sessão", () => {
    const storage = fakeStorage();

    const id = getSessionId(storage, () => UUID_A);

    expect(id).toBe(UUID_A);
    expect(storage.getItem(SESSION_STORAGE_KEY)).toBe(UUID_A);
  });

  it("reaproveita o id guardado entre recarregamentos", () => {
    const storage = fakeStorage();
    const first = getSessionId(storage, () => UUID_A);

    const afterReload = getSessionId(storage, () => UUID_B);

    expect(afterReload).toBe(first);
  });

  it("substitui um valor guardado que não é UUID", () => {
    const storage = fakeStorage({ [SESSION_STORAGE_KEY]: "lixo" });

    const id = getSessionId(storage, () => UUID_B);

    expect(id).toBe(UUID_B);
    expect(storage.getItem(SESSION_STORAGE_KEY)).toBe(UUID_B);
  });

  it("usa crypto.randomUUID por padrão", () => {
    const id = getSessionId(fakeStorage());

    expect(id).toMatch(
      /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/,
    );
  });
});
