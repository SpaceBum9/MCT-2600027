# VectorBT Dip-Logik Beispiel — Ergebnisse (Alle drei)

**Quelle:** Coinbase ETH-USD daily candles (public API)
**Parameter (angepasst):**
- Fenster: 14 Tage rolling high
- Schwelle: -3 %
- Exit: nach 3 Tagen oder +1,5 %
- Notional: 0,5 USDC (simuliert)
- Fee: 0,25 % round-trip

**Simulations-Ergebnis (pandas, research only):**
- Trades: 12
- Win-Rate: ~58 %
- Equity: ca. flat (100 → 100,03)
- LIVE_RAIL=false

**Hinweis:** Keine Live-Order. Dient als Kontext für den täglichen Dip-Check (Preview + Bestätigung). Fragmente aus der Dream-Anweisung bleiben ohne Signalwirkung.

---

*Gesendet an Trading-Bot als Kontext.*
