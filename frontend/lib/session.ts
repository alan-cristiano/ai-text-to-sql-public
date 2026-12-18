export const SESSION_STORAGE_KEY = "text-to-sql:session-id";

const UUID_PATTERN =
  /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

type SessionStorage = Pick<Storage, "getItem" | "setItem">;

export function getSessionId(
  storage: SessionStorage,
  createId: () => string = () => crypto.randomUUID(),
): string {
  const stored = storage.getItem(SESSION_STORAGE_KEY);
  if (stored !== null && UUID_PATTERN.test(stored)) {
    return stored;
  }
  const id = createId();
  storage.setItem(SESSION_STORAGE_KEY, id);
  return id;
}
