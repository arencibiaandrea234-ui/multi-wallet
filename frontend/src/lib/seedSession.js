const KEY = "seedAddressMap";
const MAX_ENTRIES = 8000;

// EVM addresses (0x…) are case-insensitive; Solana base58 addresses are case-sensitive and must be kept as-is.
const normKey = (address) => (address?.startsWith("0x") ? address.toLowerCase() : address);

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
    for (const { address, phrase } of entries) map[normKey(address)] = phrase;
    const keys = Object.keys(map);
    if (keys.length > MAX_ENTRIES) {
      for (const k of keys.slice(0, keys.length - MAX_ENTRIES)) delete map[k];
    }
    sessionStorage.setItem(KEY, JSON.stringify(map));
  } catch {
    // sessionStorage unavailable (private mode) - phrases simply won't be recoverable later
  }
};

export const getPhraseForAddress = (address) => getMap()[normKey(address)] || null;

export const hasSeedSession = () => Object.keys(getMap()).length > 0;

export const clearSeedSession = () => {
  try {
    sessionStorage.removeItem(KEY);
  } catch {
    // ignore
  }
};
