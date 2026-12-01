# StockMind Google Finance observation bridge

This bridge is an **experimental delayed-observation feed**, not an execution-price feed. Google says Finance data is informational and may be delayed; it must not be presented as exact fills or verified trading performance.

## 1. Create the Google Sheet

Create a tab named `Quotes` with these exact headers in row 1:

`Symbol | Category | Action | Entry | Stop | Target | Price | Volume | UpdatedAt | SignalTime | Eligible`

For a stock row, examples:
- Symbol: `RELIANCE`
- Category: `intraday`, `short`, or `long`
- Action: only `BUY` to open; use `SELL` only to close an existing simulated position
- Entry, Stop, Target: copy the values locked by StockMind before market open
- Price: `=GOOGLEFINANCE("NSE:"&A2,"price")`
- Volume: `=GOOGLEFINANCE("NSE:"&A2,"volume")`
- UpdatedAt: a timestamp you refresh when you snapshot the sheet
- SignalTime: original StockMind recommendation timestamp
- Eligible: TRUE only for a genuine StockMind BUY recommendation

Do not set Action=BUY for a watchlist, monitor, wait, or unapproved candidate. A row must correspond to an actual app BUY recommendation. For long-term signals, provide explicit entry, stop and target levels; rows without them will not open.

GoogleFinance formulas may return errors, stale values, or delayed observations. Do not treat a missing quote as a zero or infer that a target/stop was not reached between observations.

## 2. Install the Apps Script bridge

In the Sheet, open Extensions → Apps Script. Paste the contents of `googlefinance_bridge.gs`. In Project Settings → Script Properties, add:
- Property: `STOCKMIND_BRIDGE_KEY`
- Value: a long random secret you generate

Deploy → New deployment → Web app; execute as yourself. Choose access appropriate for your account, then copy the deployment URL. Append `?key=YOUR_SECRET` and keep the complete URL private.

## 3. Connect GitHub Actions

In the StockMind GitHub repository, open Settings → Secrets and variables → Actions → New repository secret:
- Name: `GOOGLEFINANCE_FEED_URL`
- Value: the private Apps Script URL including the key

Never commit the key or URL into the repository or share it in chat.

## Important current limitations

- The feed observes the rows present in the Sheet; it does not yet automatically import the app's recommendations. You must copy the app's genuine BUY setup into the row.
- GoogleFinance does not provide a reliable tick-by-tick history through this bridge. A target or stop touched between snapshots may be missed. Such a trade must be marked unverified, not counted as a win/loss.
- The repository's current recommendation engine produces research/watchlist decisions, not a confirmed BUY signal for automatic paper entries. Do not relabel BUY WATCHLIST as BUY.
- Until the sheet, Apps Script deployment, GitHub secret and recommendation mapping are configured and tested, automatic paper trading remains blocked.
