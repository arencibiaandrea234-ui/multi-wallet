const KEY = "seedSession";

export const saveSeedSession = (phrase, wordCount) => {
  try {
    sessionStorage.setItem(KEY, JSON.stringify({ phrase, wordCount, savedAt: Date.now() }));
  } catch {
    // sessionStorage unavailable (private mode) - phrase simply won't be recoverable later
  }
};

export const getSeedSession = () => {
  try {
    const raw = sessionStorage.getItem(KEY);
    return raw ? JSON.parse(raw) : null;
  } catch {
    return null;
  }
};

export const clearSeedSession = () => {
  try {
    sessionStorage.removeItem(KEY);
  } catch {
    // ignore
  }
};
