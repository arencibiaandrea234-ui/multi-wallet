// Derive N BTC segwit (m/84') + legacy (m/44'/0') addresses from a fresh random mnemonic for load testing
const { Mnemonic, HDNodeWallet, sha256, ripemd160, randomBytes, getBytes } = require("/app/frontend/node_modules/ethers");
const { bech32 } = require("/app/frontend/node_modules/bech32");
const bs58check = require("/app/frontend/node_modules/bs58check");
const n = parseInt(process.argv[2] || "40", 10);
const phrase = Mnemonic.fromEntropy(randomBytes(16)).phrase;
const out = [];
for (let i = 0; i < n; i++) {
  const s = HDNodeWallet.fromPhrase(phrase, undefined, `m/84'/0'/0'/0/${i}`);
  const h = getBytes(ripemd160(sha256(s.publicKey)));
  out.push({ address: bech32.encode("bc", [0, ...bech32.toWords(h)]), chain_type: "bitcoin", derivation_index: i, label: `TEST_btc_sw_${i}` });
  const l = HDNodeWallet.fromPhrase(phrase, undefined, `m/44'/0'/0'/0/${i}`);
  const hl = getBytes(ripemd160(sha256(l.publicKey)));
  const enc = (bs58check.default || bs58check).encode(Buffer.concat([Buffer.from([0]), Buffer.from(hl)]));
  out.push({ address: enc, chain_type: "bitcoin", derivation_index: i, label: `TEST_btc_lg_${i}` });
}
console.log(JSON.stringify({ phrase, addresses: out }));
