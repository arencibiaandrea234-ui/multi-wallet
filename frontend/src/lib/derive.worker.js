import { deriveAllChainsAtAsync, isValidMnemonic } from "./mnemonic";

// Validates (bip39 checksum) AND derives every chain for each of the given phrases, fully inside this
// worker thread — the checksum check is the part that actually costs CPU (it hashes the phrase), so it
// must never run on the main thread, same as key derivation itself.
self.onmessage = async (e) => {
  const { id, lines, indices, phrase, allowedTypes } = e.data;
  try {
    const results = [];
    if (lines) {
      for (const line of lines) {
        const words = line.split(" ");
        if (words.length !== 12 || !isValidMnemonic(line)) {
          results.push(null);
          continue;
        }
        results.push(await deriveAllChainsAtAsync(line, 0, allowedTypes));
      }
    } else {
      // same (already-validated) phrase, many account indices — for "uma frase, várias contas"
      for (const idx of indices) results.push(await deriveAllChainsAtAsync(phrase, idx, allowedTypes));
    }
    self.postMessage({ id, results });
  } catch (err) {
    self.postMessage({ id, error: String(err) });
  }
};
