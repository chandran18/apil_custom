# USD Price List — User Manual (Alu)

## 1. What this does

Alu now runs **two selling price lists side by side**:

| Price list | Currency | Used for |
|---|---|---|
| `Standard Selling` | KES | Local/KES customers |
| `USD` | USD | USD customers |

The system picks the correct price list **from the document currency**, which
is itself taken from the customer's **Default Currency**. This applies to:

- Quotation
- Sales Order
- Sales Invoice

USD documents keep **all APIL commercial settings**: catalogue/actual weight
basis, Rate/Kg derivation, and the customer PC/Non-PC discount. The USD Price
List supplies the **gross per-piece rate**, which is converted to the implied
USD/Kg and then passed through the same calculation used for KES. `Rate/Kg`
shows the resulting USD/Kg after discount.

When the invoice is submitted, ERPNext posts the party/bank leg of the
General Ledger entry in **USD** (using the USD Receivable Control account),
with the KES equivalent recorded alongside. Income and VAT remain in the
company currency (KES), which is normal ERPNext multi-currency behaviour.

---

## 2. One-time setup (Administrator / Accounts manager)

### 2.1 Currency and exchange rate

1. Go to **Currency** → confirm `USD` is **Enabled**.
2. Go to **Currency Exchange** → make sure there is a current
   `USD → KES` rate with the correct date. The system uses this to fill
   the invoice **Conversion Rate**.
   - Existing rate on this site: `129.9 KES per 1 USD` dated `2025-01-01`.
   - Update it whenever the commercial rate changes.

### 2.2 The USD Price List

1. Go to **Price List** → `USD`.
   - Currency must be `USD`.
   - **Selling** must be ticked; **Buying** unticked.
2. Go to **Item Price** and add/maintain the USD rate for every item sold to
   USD customers. Enter the **per-piece USD rate**, e.g. `AP 3005 P/C = 6.6`.
   - Do **not** enter KES rates in the USD list.
   - Items missing from the USD list will fetch a zero/blank rate — add them
     before quoting.

### 2.3 Customer setup — USD customers

Open the Customer record and set:

| Field | Value |
|---|---|
| Default Currency | `USD` |
| Default Price List | your KES list (e.g. `Standard Selling`) — used only as fallback |
| Default Price List (USD) *(custom field)* | `USD` |
| Accounting → Party Account | `1.1.1.2 - Receivable Control USD - Ap` |

Already configured this way: `Hudan Trading LTD`, `Opera Chemical SMC Limited`.

### 2.4 Customer setup — KES customers

| Field | Value |
|---|---|
| Default Currency | `KES` |
| Default Price List | `Standard Selling` |
| Default Price List (USD) | leave blank |
| Accounting → Party Account | normal KES Receivables Control |

---

## 3. Daily use

### 3.1 Quotation

1. Create a new **Quotation** and choose the customer.
2. The **Currency** and **Price List** fields are filled automatically from
   the customer record. Confirm they show `USD` / `USD` for USD customers.
3. Add items. Rates are fetched from the selected list:
   - KES customers → rates from `Standard Selling`, with Rate/Kg derived from
     `APIL Settings → Default Rate/Kg` less the customer discount.
   - USD customers → gross rates from the `USD` price list, converted to the
     implied USD/Kg using the item's catalogue/actual weight, then reduced by
     the same customer discount. The final per-piece rate is recalculated from
     weight × discounted Rate/Kg exactly as for KES.
4. **Rate per Kg** is read-only on quotations. For USD lines it shows the
   discounted USD/Kg that produced the line rate.

   Example: `AP 3005 P/C` at `6.60 USD`, catalogue weight `1.1 kg`, Hudan PC
   discount `10%` → base `6.00 USD/kg`, discounted `5.40 USD/kg`, final line
   rate `5.94 USD`.

### 3.2 Sales Order and Sales Invoice

1. Create from the quotation (**Create → Sales Order / Sales Invoice**) or
   directly. The currency and price list carry over from the customer.
2. On the **Sales Invoice**, check the **Conversion Rate** before submitting.
   It should match the current `USD → KES` rate in Currency Exchange.
3. Submit as usual. The customer ledger will show the USD amount; the GL will
   have the USD Receivable entry plus the KES income/VAT entries.

### 3.3 Receiving payment

Use a **Payment Entry** with:

- Payment Type: `Receive`
- Currency: `USD`
- Paid To/From Account: any USD bank/cash account (for example the I & M
  Bank USD or DTB Bank USD account configured in Accounts)
- Reference: the USD Sales Invoice

This keeps the customer ledger in USD and posts the bank leg in USD.

---

## 4. Manual overrides and edge cases

- If you deliberately change **Customer** or **Currency** on a document, the
  system re-selects the matching price list on save. To keep a manual price
  list choice, avoid changing those two fields afterwards.
- If you change only the **Price List** manually (customer/currency unchanged),
  your choice is preserved.
- If a USD customer is accidentally left on `Standard Selling`, the system
  will switch it to `USD` on save because the document currency is USD.
- Quotation → Sales Order → Sales Invoice conversion keeps the USD currency;
  you should not need to change it manually.

---

## 5. Troubleshooting

| Symptom | Check |
|---|---|
| USD customer gets KES prices | Customer Default Currency = `USD`; Customer Default Price List (USD) = `USD`; document Currency = `USD` |
| Rate is zero on a USD line | Item Price missing in the `USD` price list |
| Invoice conversion rate wrong | Currency Exchange `USD → KES` rate/date |
| GL receivable entry is in KES | Customer Party Account must be the USD Receivable Control account |
| Payment cannot be posted in USD | Use a USD bank/cash account and Payment Entry Currency = `USD` |

---

## 6. What is intentionally NOT changed

- Stock valuation / Stock Ledger Entry remains in **KES** (company currency).
- Income, VAT and expense accounts remain in **KES**.
- KES customer behaviour, including the locked Quotation Rate/Kg, is unchanged.
