import { deriveAllChainsAtAsync } from "./mnemonic";

self.onmessage = async (e) => {
  const { id, phrases, allowedTypes } = e.data;
  try {
    const results = [];
    for (const p of phrases) results.push(await deriveAllChainsAtAsync(p, 0, allowedTypes));
    self.postMessage({ id, results });
  } catch (err) {
    self.postMessage({ id, error: String(err) });
  }
};
