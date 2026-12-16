const DATABASE_NAME = 'ray-workbench-drafts';
const DATABASE_VERSION = 1;
const STORE_NAME = 'drafts';

let databasePromise: Promise<IDBDatabase> | null = null;

function openDatabase(): Promise<IDBDatabase> {
  if (databasePromise) return databasePromise;
  databasePromise = new Promise((resolve, reject) => {
    if (typeof indexedDB === 'undefined') {
      reject(new Error('IndexedDB unavailable'));
      return;
    }
    const request = indexedDB.open(DATABASE_NAME, DATABASE_VERSION);
    request.onupgradeneeded = () => {
      const database = request.result;
      if (!database.objectStoreNames.contains(STORE_NAME)) {
        database.createObjectStore(STORE_NAME);
      }
    };
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error || new Error('IndexedDB open failed'));
  }).catch((error) => {
    databasePromise = null;
    throw error;
  });
  return databasePromise;
}

function transactionRequest<T>(
  mode: IDBTransactionMode,
  operation: (store: IDBObjectStore) => IDBRequest<T>,
): Promise<T> {
  return openDatabase().then(database => new Promise<T>((resolve, reject) => {
    const transaction = database.transaction(STORE_NAME, mode);
    const request = operation(transaction.objectStore(STORE_NAME));
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error || new Error('IndexedDB request failed'));
    transaction.onabort = () => reject(transaction.error || new Error('IndexedDB transaction aborted'));
  }));
}

function fallbackKey(key: string): string {
  return `indexeddb-fallback:${key}`;
}

export async function getStoredDraft<T>(key: string): Promise<T | null> {
  try {
    const stored = (await transactionRequest<T | undefined>('readonly', store => store.get(key))) || null;
    if (stored) return stored;
    const legacy = localStorage.getItem(key);
    if (!legacy) return null;
    const parsed = JSON.parse(legacy) as T;
    await transactionRequest<IDBValidKey>('readwrite', store => store.put(parsed, key));
    localStorage.removeItem(key);
    return parsed;
  } catch {
    const raw = localStorage.getItem(fallbackKey(key)) || localStorage.getItem(key);
    if (!raw) return null;
    try {
      const parsed = JSON.parse(raw) as T;
      localStorage.removeItem(key);
      return parsed;
    } catch {
      localStorage.removeItem(fallbackKey(key));
      localStorage.removeItem(key);
      return null;
    }
  }
}

export async function putStoredDraft<T>(key: string, value: T): Promise<void> {
  try {
    await transactionRequest<IDBValidKey>('readwrite', store => store.put(value, key));
  } catch {
    localStorage.setItem(fallbackKey(key), JSON.stringify(value));
  }
}

export async function deleteStoredDraft(key: string): Promise<void> {
  try {
    await transactionRequest<undefined>('readwrite', store => store.delete(key) as IDBRequest<undefined>);
  } catch {
    localStorage.removeItem(fallbackKey(key));
  }
  localStorage.removeItem(key);
}
