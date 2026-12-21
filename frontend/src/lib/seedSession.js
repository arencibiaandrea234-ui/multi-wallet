const KEY = "seedAddressMap";
const MAX_ENTRIES = 8000;

const getMap = () => {
  try {
    return JSON.parse(sessionStorage.getItem(KEY) || "{}");
  } catch {
    return {};
  }
};

export const saveAddressPhrases = (entries) => {
  try {
    const map = getMap();
    for (const { address, phrase } of entries) map[address.toLowerCase()] = phrase;
    const keys = Object.keys(map);
    if (keys.length > MAX_ENTRIES) {
      for (const k of keys.slice(0, keys.length - MAX_ENTRIES)) delete map[k];
    }
    sessionStorage.setItem(KEY, JSON.stringify(map));
  } catch {
    // sessionStorage unavailable (private mode) - phrases simply won't be recoverable later
  }
};

export const getPhraseForAddress = (address) => getMap()[address?.toLowerCase()] || null;

export const hasSeedSession = () => Object.keys(getMap()).length > 0;

export const clearSeedSession = () => {
  try {
    sessionStorage.removeItem(KEY);
  } catch {
    // ignore
  }
};
