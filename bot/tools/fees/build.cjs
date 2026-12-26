// Builds pump.fun's own creator-fee payout for a coin and prints it unsigned. It never sees a private key: the bot's
// signer checks and signs what comes out (fly_trader/signer/core.py, sign_payout).
//   RPC_URL=... node build.cjs <coin mint> <treasury wallet>
const { Connection, PublicKey, TransactionMessage, VersionedTransaction } = require("@solana/web3.js");
const pump = require("@pump-fun/pump-sdk");       // its CommonJS build: the ES one does not load in plain Node
const out = (o) => { process.stdout.write(JSON.stringify(o)); process.exit(0); };
(async () => {
try {
  const mint = new PublicKey(process.argv[2]), me = new PublicKey(process.argv[3]);
  const conn = new Connection(process.env.RPC_URL, "confirmed"), sdk = new pump.OnlinePumpSdk(conn);
  const info = await conn.getAccountInfo(pump.feeSharingConfigPda(mint));
  if (!info) out({ share_bps: 0, why: "the coin has no fee sharing set up on pump.fun yet" });
  const cfg = pump.PUMP_SDK.decodeSharingConfig(info);
  const share = cfg.shareholders.find((s) => s.address.equals(me));
  if (!cfg.mint.equals(mint) || !share) out({ share_bps: 0, why: "the coin's fee sharing does not name the treasury wallet" });
  const { instructions } = await sdk.buildDistributeCreatorFeesInstructions(mint, { payer: me });
  const { blockhash } = await conn.getLatestBlockhash();
  const tx = new VersionedTransaction(new TransactionMessage({ payerKey: me, recentBlockhash: blockhash, instructions }).compileToV0Message());
  out({ share_bps: share.shareBps, tx: Buffer.from(tx.serialize()).toString("base64") });
} catch (e) {
  process.stderr.write(String(e?.name ?? "error")); process.exit(1);   // the message may hold the RPC address
}
})();
