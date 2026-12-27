import { Mnemonic, HDNodeWallet, SigningKey, keccak256, ripemd160, sha256 } from "ethers";
import { derivePath } from "ed25519-hd-key";
import { getPublicKey } from "@noble/ed25519";
import bs58 from "bs58";
import bs58checkPkg from "bs58check";
import { bech32 } from "bech32";

const bs58check = bs58checkPkg.default || bs58checkPkg;

const EVM_PATH = "m/44'/60'/0'/0";
const solanaPath = (index) => `m/44'/501'/${index}'/0'`;
const tronPath = (index) => `m/44'/195'/0'/0/${index}`;
const btcLegacyPath = (index) => `m/44'/0'/0'/0/${index}`;
const btcSegwitPath = (index) => `m/84'/0'/0'/0/${index}`;

export const deriveSolanaAddressAt = (phrase, index) => {
  try {
    const clean = phrase.trim().toLowerCase().split(/\s+/).join(" ");
    const seedHex = Mnemonic.fromPhrase(clean).computeSeed().slice(2);
    const { key } = derivePath(solanaPath(index), seedHex);
    return bs58.encode(getPublicKey(key));
  } catch {
    return null;
  }
};

export const deriveSolanaAddresses = (phrase, count) => {
  const out = [];
  for (let i = 0; i < count; i++) out.push({ index: i, address: deriveSolanaAddressAt(phrase, i) });
  return out;
};

export const solanaDerivationPath = (index) => solanaPath(index);

export const isValidMnemonic = (phrase) => {
  try {
    return Mnemonic.isValidMnemonic(phrase.trim().toLowerCase().split(/\s+/).join(" "));
  } catch {
    return false;
  }
};

export const deriveEvmAddresses = (phrase, count) => {
  const clean = phrase.trim().toLowerCase().split(/\s+/).join(" ");
  const mnemonic = Mnemonic.fromPhrase(clean);
  const root = HDNodeWallet.fromMnemonic(mnemonic, EVM_PATH);
  const out = [];
  for (let i = 0; i < count; i++) {
    out.push({ index: i, address: root.deriveChild(i).address });
  }
  return out;
};

export const deriveEvmAddressAt = (phrase, index) => {
  try {
    const clean = phrase.trim().toLowerCase().split(/\s+/).join(" ");
    const mnemonic = Mnemonic.fromPhrase(clean);
    const root = HDNodeWallet.fromMnemonic(mnemonic, EVM_PATH);
    return root.deriveChild(index).address;
  } catch {
    return null;
  }
};

export const derivationPath = (index) => `${EVM_PATH}/${index}`;

const hexToBytes = (hex) => {
  const clean = hex.startsWith("0x") ? hex.slice(2) : hex;
  const out = new Uint8Array(clean.length / 2);
  for (let i = 0; i < out.length; i++) out[i] = parseInt(clean.slice(i * 2, i * 2 + 2), 16);
  return out;
};
const concatBytes = (...arrays) => {
  const total = arrays.reduce((n, a) => n + a.length, 0);
  const out = new Uint8Array(total);
  let offset = 0;
  for (const a of arrays) {
    out.set(a, offset);
    offset += a.length;
  }
  return out;
};

export const deriveTronAddressAt = (phrase, index) => {
  try {
    const clean = phrase.trim().toLowerCase().split(/\s+/).join(" ");
    const wallet = HDNodeWallet.fromMnemonic(Mnemonic.fromPhrase(clean), tronPath(index));
    const uncompressed = SigningKey.computePublicKey(wallet.publicKey, false);
    const hash = keccak256("0x" + uncompressed.slice(4));
    const last20 = hexToBytes(hash.slice(-40));
    const payload = concatBytes(new Uint8Array([0x41]), last20);
    return bs58check.encode(payload);
  } catch {
    return null;
  }
};

export const tronDerivationPath = (index) => tronPath(index);

export const deriveBitcoinAddressesAt = (phrase, index) => {
  try {
    const clean = phrase.trim().toLowerCase().split(/\s+/).join(" ");
    const mnemonic = Mnemonic.fromPhrase(clean);
    const legacyWallet = HDNodeWallet.fromMnemonic(mnemonic, btcLegacyPath(index));
    const legacyHash160 = hexToBytes(ripemd160(sha256(legacyWallet.publicKey)));
    const legacy = bs58check.encode(concatBytes(new Uint8Array([0x00]), legacyHash160));

    const segwitWallet = HDNodeWallet.fromMnemonic(mnemonic, btcSegwitPath(index));
    const segwitHash160 = hexToBytes(ripemd160(sha256(segwitWallet.publicKey)));
    const words = bech32.toWords(segwitHash160);
    const segwit = bech32.encode("bc", [0, ...words]);

    return { legacy, segwit };
  } catch {
    return { legacy: null, segwit: null };
  }
};

export const btcLegacyDerivationPath = (index) => btcLegacyPath(index);
export const btcSegwitDerivationPath = (index) => btcSegwitPath(index);

const cleanPhrase = (phrase) => phrase.trim().toLowerCase().split(/\s+/).join(" ");

const seedFromPhraseNative = async (clean) => {
  const enc = new TextEncoder();
  const key = await crypto.subtle.importKey("raw", enc.encode(clean.normalize("NFKD")), "PBKDF2", false, ["deriveBits"]);
  const bits = await crypto.subtle.deriveBits({ name: "PBKDF2", salt: enc.encode("mnemonic"), iterations: 2048, hash: "SHA-512" }, key, 512);
  return "0x" + Array.from(new Uint8Array(bits), (b) => b.toString(16).padStart(2, "0")).join("");
};

export const deriveAllChainsAt = (phrase, index, allowedTypes = null) => {
  try {
    const clean = cleanPhrase(phrase);
    return deriveAllFromSeed(Mnemonic.fromPhrase(clean).computeSeed(), index, allowedTypes);
  } catch {
    return [];
  }
};

// Native (WebCrypto) PBKDF2 is much faster than the JS one.
export const deriveAllChainsAtAsync = async (phrase, index, allowedTypes = null) => {
  try {
    const clean = cleanPhrase(phrase);
    if (!globalThis.crypto?.subtle) return deriveAllChainsAt(phrase, index, allowedTypes);
    return deriveAllFromSeed(await seedFromPhraseNative(clean), index, allowedTypes);
  } catch {
    return deriveAllChainsAt(phrase, index, allowedTypes);
  }
};

const deriveAllFromSeed = (seed, index, allowedTypes) => {
  const want = (t) => !allowedTypes || allowedTypes.includes(t);
  try {
    const root = HDNodeWallet.fromSeed(seed);
    const out = [];
    if (want("evm")) out.push({ chain_type: "evm", variant: null, labelTag: "EVM", address: root.derivePath(`${EVM_PATH}/${index}`).address });
    if (want("solana")) {
      const { key } = derivePath(solanaPath(index), seed.slice(2));
      out.push({ chain_type: "solana", variant: null, labelTag: "SOL", address: bs58.encode(getPublicKey(key)) });
    }
    if (want("tron")) {
      const w = root.derivePath(tronPath(index));
      const hash = keccak256("0x" + SigningKey.computePublicKey(w.publicKey, false).slice(4));
      out.push({ chain_type: "tron", variant: null, labelTag: "TRX", address: bs58check.encode(concatBytes(new Uint8Array([0x41]), hexToBytes(hash.slice(-40)))) });
    }
    if (want("bitcoin")) {
      const h160 = (path) => hexToBytes(ripemd160(sha256(root.derivePath(path).publicKey)));
      out.push({ chain_type: "bitcoin", variant: "legacy", labelTag: "BTC-L", address: bs58check.encode(concatBytes(new Uint8Array([0x00]), h160(btcLegacyPath(index)))) });
      out.push({ chain_type: "bitcoin", variant: "segwit", labelTag: "BTC", address: bech32.encode("bc", [0, ...bech32.toWords(h160(btcSegwitPath(index)))]) });
    }
    return out.filter((e) => e.address);
  } catch {
    return [];
  }
};

export const splitPhraseLines = (text) =>
  text
    .split(/\r?\n/)
    .map((l) => l.trim().toLowerCase().split(/\s+/).filter(Boolean).join(" "))
    .filter(Boolean);

