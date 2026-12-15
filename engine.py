import datetime
import casparser
import pandas as pd
import numpy as np
from scipy.optimize import newton
from openpyxl.styles import Font, PatternFill

def analyze(cas_pdf_path, cas_password, output_filename):
	data = casparser.read_cas_pdf(cas_pdf_path, cas_password)
	transactions = []
	scheme_valuations = {}
	current_portfolio_value = 0.0
	valuation_dates = []
	for folio in data.folios:
		for scheme in folio.schemes:
			scheme_name = str(scheme.scheme).strip()
			val = 0.0
			if scheme.valuation:
				if scheme.valuation.value:
					val = float(scheme.valuation.value)
					current_portfolio_value += val
				if scheme.valuation.date:
					valuation_dates.append(pd.to_datetime(scheme.valuation.date))
			scheme_valuations[scheme_name] = scheme_valuations.get(scheme_name, 0.0) + val
			for txn in scheme.transactions:
				if txn.amount is None or float(txn.amount) == 0:
					continue
				txn_type = str(txn.type).upper()
				amount = float(txn.amount)
				txn_date = txn.date
				if any(k in txn_type for k in ["PURCHASE", "SIP", "SWITCH_IN", "STP_IN"]):
					transactions.append({
						"Date": txn_date,
						"Folio": folio.folio,
						"Scheme": scheme_name,
						"Type": "PURCHASE",
						"Gross Amount": abs(amount),
						"XIRR Cash Flow": -abs(amount)
					})
				elif any(k in txn_type for k in ["REDEMPTION", "SWP", "SWITCH_OUT", "STP_OUT", "DIVIDEND_PAYOUT"]):
					transactions.append({
						"Date": txn_date,
						"Folio": folio.folio,
						"Scheme": scheme_name,
						"Type": "REDEMPTION",
						"Gross Amount": abs(amount),
						"XIRR Cash Flow": abs(amount)
					})
	if not transactions:
		raise ValueError("No transactions found in the Detailed CAS")
	df = pd.DataFrame(transactions)
	df["Date"] = pd.to_datetime(df["Date"])
	df = df.sort_values("Date").reset_index(drop=True)
	# Determine Start Date and Valuation Date from CAS
	if getattr(data, "statement_period", None) and getattr(data.statement_period, "from_", None):
		start_date_obj = pd.to_datetime(data.statement_period.from_)
	else:
		start_date_obj = df["Date"].min()
	if valuation_dates:
		val_date_obj = max(valuation_dates)
	elif getattr(data, "statement_period", None) and getattr(data.statement_period, "to", None):
		val_date_obj = pd.to_datetime(data.statement_period.to)
	else:
		val_date_obj = pd.to_datetime(datetime.date.today())
	start_date_str = start_date_obj.strftime("%d-%b-%Y")
	val_date_str = val_date_obj.strftime("%d-%b-%Y")
	report_heading = f"TRUE MUTUAL FUND PERFORMANCE REPORT ({start_date_str} - {val_date_str})"
	# ==========================================
	# 3. XIRR ENGINE & PORTFOLIO METRICS
	# ==========================================
	def calculate_xirr(dates, cash_flows):
		if not (any(f > 0 for f in cash_flows) and any(f < 0 for f in cash_flows)):
			return None
		days = np.array([(d - dates[0]).days for d in dates], dtype=float)
		flows = np.array(cash_flows, dtype=float)
		if np.max(days) == 0:
			return None
		def xnpv(rate):
			if rate <= -1.0:
				return float("inf")
			return np.sum(flows / ((1.0 + rate) ** (days / 365.0)))
		for guess in [0.12, 0.0, -0.2, 0.5, -0.5]:
			try:
				res = newton(xnpv, x0=guess, maxiter=200)
				if -0.9999 < res < 100.0:
					return res * 100
			except Exception:
				continue
		return None
	total_purchases = df[df["Type"] == "PURCHASE"]["Gross Amount"].sum()
	total_redemptions = df[df["Type"] == "REDEMPTION"]["Gross Amount"].sum()
	net_invested_capital = total_purchases - total_redemptions
	true_rupee_profit = current_portfolio_value - net_invested_capital
	xirr_dates = list(df["Date"]) + [val_date_obj]
	xirr_flows = list(df["XIRR Cash Flow"]) + [current_portfolio_value]
	true_xirr = calculate_xirr(xirr_dates, xirr_flows)
	total_days = max((val_date_obj - df["Date"].iloc[0]).days, 1)
	df["Weight"] = (val_date_obj - df["Date"]).dt.days / total_days
	df["Net Flow"] = -df["XIRR Cash Flow"]
	weighted_capital = (df["Net Flow"] * df["Weight"]).sum()
	true_cumulative_return_pct = (true_rupee_profit / weighted_capital) * 100 if abs(weighted_capital) > 1e-9 else None
	# ==========================================
	# 4. FINANCIAL YEAR-WISE SUMMARY (APR - MAR)
	# ==========================================
	def get_fy_start_year(dt):
		return dt.year if dt.month >= 4 else dt.year - 1
	def format_fy_label(start_yr):
		return f"FY {start_yr}-{str(start_yr + 1)[-2:]}"
	df["FY_Start"] = df["Date"].apply(get_fy_start_year)
	first_fy_start = min(get_fy_start_year(start_date_obj), df["FY_Start"].min())
	last_fy_start = get_fy_start_year(val_date_obj)
	fy_rows = []
	running_net_capital = 0.0
	for yr in range(first_fy_start, last_fy_start + 1):
		fy_df = df[df["FY_Start"] == yr]
		fy_purch = fy_df[fy_df["Type"] == "PURCHASE"]["Gross Amount"].sum()
		fy_redemp = fy_df[fy_df["Type"] == "REDEMPTION"]["Gross Amount"].sum()
		fy_net = fy_purch - fy_redemp
		running_net_capital += fy_net
		fy_rows.append({
			"Financial Year": format_fy_label(yr),
			"Gross Purchases": fy_purch,
			"Harvested / Redemptions": fy_redemp,
			"Net Cash Flow Added": fy_net,
			"Cumulative Net Capital": running_net_capital,
			"Transaction Count": len(fy_df)
		})
	fy_df_out = pd.DataFrame(fy_rows)
	# ==========================================
	# 5. SCHEME-WISE PERFORMANCE BREAKDOWN
	# ==========================================
	scheme_rows = []
	all_schemes = sorted(set(df["Scheme"].unique()).union(set(scheme_valuations.keys())))
	for sch in all_schemes:
		sch_df = df[df["Scheme"] == sch]
		sch_purchases = sch_df[sch_df["Type"] == "PURCHASE"]["Gross Amount"].sum()
		sch_redemptions = sch_df[sch_df["Type"] == "REDEMPTION"]["Gross Amount"].sum()
		sch_net_invested = sch_purchases - sch_redemptions
		sch_val = scheme_valuations.get(sch, 0.0)
		sch_profit = sch_val - sch_net_invested
		sch_dates = list(sch_df["Date"])
		sch_flows = list(sch_df["XIRR Cash Flow"])
		if sch_val > 0.01:
			sch_dates.append(val_date_obj)
			sch_flows.append(sch_val)
		sch_xirr = calculate_xirr(sch_dates, sch_flows)
		status = "Active" if sch_val > 0.01 else "Exited / Harvested"
		scheme_rows.append({
			"Scheme Name": sch,
			"Status": status,
			"Gross Purchases": sch_purchases,
			"Gross Redemptions": sch_redemptions,
			"Net Invested Capital": sch_net_invested,
			"Current Value": sch_val,
			"True Rupee Profit": sch_profit,
			"XIRR (%)": round(sch_xirr, 2) if sch_xirr is not None else "N/A"
		})
	scheme_df = pd.DataFrame(scheme_rows)
	scheme_df = scheme_df.sort_values(
		by=["Current Value", "True Rupee Profit"], ascending=[False, False]
	).reset_index(drop=True)
	# ==========================================

	summary_rows = [
		["Metric", "Value"],
		["Statement Period", f"{start_date_str} to {val_date_str}"],
		["Total Gross Purchases (incl. harvested)", total_purchases],
		["Total Gross Redemptions (harvested)", total_redemptions],
		["Net Out-of-Pocket Capital", net_invested_capital],
		["Current Portfolio Value (as of Valuation Date)", current_portfolio_value],
		["TRUE LIFETIME RUPEE PROFIT", true_rupee_profit],
		["TRUE ANNUALIZED XIRR (%)", round(true_xirr, 2) if true_xirr is not None else "N/A"],
		["TRUE CUMULATIVE ABSOLUTE RETURN (%)", round(true_cumulative_return_pct, 2) if true_cumulative_return_pct is not None else "N/A"],
	]
	summary_df = pd.DataFrame(summary_rows[1:], columns=summary_rows[0])
	ledger_df = df[["Date", "Folio", "Scheme", "Type", "Gross Amount", "XIRR Cash Flow"]].copy()
	ledger_df["Date"] = ledger_df["Date"].dt.strftime("%Y-%m-%d")
	with pd.ExcelWriter(output_filename, engine="openpyxl") as writer:
			header_fill = PatternFill(start_color="D9E1F2", end_color="D9E1F2", fill_type="solid")
			total_fill = PatternFill(start_color="F2F2F2", end_color="F2F2F2", fill_type="solid")
			# SHEET 1: Performance Summary
			summary_df.to_excel(writer, sheet_name="Performance Summary", startrow=2, index=False)
			ws_summary = writer.sheets["Performance Summary"]
			ws_summary["A1"] = report_heading
			ws_summary["A1"].font = Font(size=13, bold=True, color="1F4E78")
			for cell in ws_summary[3]:
				cell.font = Font(bold=True)
				cell.fill = header_fill
			for r in (5,6,7,8,9):
				ws_summary[f"B{r}"].number_format = "₹#,##0.00"
			for r in (10,11):
				ws_summary[f"B{r}"].number_format = '0.00"%"'
			for r in (9,10,11):
				ws_summary[f"A{r}"].font = Font(bold=True)
				ws_summary[f"B{r}"].font = Font(bold=True)
			ws_summary.column_dimensions["A"].width = 48
			ws_summary.column_dimensions["B"].width = 28
			# SHEET 2: FY-Wise Cash Flow Summary
			fy_df_out.to_excel(writer, sheet_name="FY-Wise Cash Flow Summary", index=False)
			ws_fy = writer.sheets["FY-Wise Cash Flow Summary"]
			for cell in ws_fy[1]:
				cell.font = Font(bold=True)
				cell.fill = header_fill
			last_fy_data_row = len(fy_df_out) + 1
			for row_idx in range(2, last_fy_data_row + 1):
				for col_letter in ["B", "C", "D", "E"]:
					ws_fy[f"{col_letter}{row_idx}"].number_format = "₹#,##0.00"
			fy_total_row = last_fy_data_row + 1
			ws_fy[f"A{fy_total_row}"] = "TOTAL"
			ws_fy[f"B{fy_total_row}"] = f"=SUM(B2:B{last_fy_data_row})"
			ws_fy[f"C{fy_total_row}"] = f"=SUM(C2:C{last_fy_data_row})"
			ws_fy[f"D{fy_total_row}"] = f"=SUM(D2:D{last_fy_data_row})"
			ws_fy[f"E{fy_total_row}"] = f"=E{last_fy_data_row}"
			ws_fy[f"F{fy_total_row}"] = f"=SUM(F2:F{last_fy_data_row})"
			for col_letter in ["A", "B", "C", "D", "E", "F"]:
				cell = ws_fy[f"{col_letter}{fy_total_row}"]
				cell.font = Font(bold=True)
				cell.fill = total_fill
				if col_letter in ["B", "C", "D", "E"]:
					cell.number_format = "₹#,##0.00"
			ws_fy.column_dimensions["A"].width = 18
			ws_fy.column_dimensions["B"].width = 20
			ws_fy.column_dimensions["C"].width = 24
			ws_fy.column_dimensions["D"].width = 22
			ws_fy.column_dimensions["E"].width = 24
			ws_fy.column_dimensions["F"].width = 20
			# SHEET 3: Scheme-Wise Performance
			scheme_df.to_excel(writer, sheet_name="Scheme-Wise Performance", index=False)
			ws_scheme = writer.sheets["Scheme-Wise Performance"]
			for cell in ws_scheme[1]:
				cell.font = Font(bold=True)
				cell.fill = header_fill
			last_sch_data_row = len(scheme_df) + 1
			for row_idx in range(2, last_sch_data_row + 1):
				for col_letter in ["C", "D", "E", "F", "G"]:
					ws_scheme[f"{col_letter}{row_idx}"].number_format = "₹#,##0.00"
				if isinstance(ws_scheme[f"H{row_idx}"].value, (int, float)):
					ws_scheme[f"H{row_idx}"].number_format = '0.00"%"'
			sch_total_row = last_sch_data_row + 1
			ws_scheme[f"A{sch_total_row}"] = "TOTAL PORTFOLIO"
			ws_scheme[f"B{sch_total_row}"] = ""
			ws_scheme[f"C{sch_total_row}"] = f"=SUM(C2:C{last_sch_data_row})"
			ws_scheme[f"D{sch_total_row}"] = f"=SUM(D2:D{last_sch_data_row})"
			ws_scheme[f"E{sch_total_row}"] = f"=SUM(E2:E{last_sch_data_row})"
			ws_scheme[f"F{sch_total_row}"] = f"=SUM(F2:F{last_sch_data_row})"
			ws_scheme[f"G{sch_total_row}"] = f"=SUM(G2:G{last_sch_data_row})"
			ws_scheme[f"H{sch_total_row}"] = round(true_xirr, 2) if true_xirr is not None else "N/A"
			for col_letter in ["A", "B", "C", "D", "E", "F", "G", "H"]:
				cell = ws_scheme[f"{col_letter}{sch_total_row}"]
				cell.font = Font(bold=True)
				cell.fill = total_fill
				if col_letter in ["C", "D", "E", "F", "G"]:
					cell.number_format = "₹#,##0.00"
				elif col_letter == "H":
					cell.number_format = '0.00"%"'
			ws_scheme.column_dimensions["A"].width = 52
			ws_scheme.column_dimensions["B"].width = 20
			ws_scheme.column_dimensions["C"].width = 18
			ws_scheme.column_dimensions["D"].width = 18
			ws_scheme.column_dimensions["E"].width = 22
			ws_scheme.column_dimensions["F"].width = 18
			ws_scheme.column_dimensions["G"].width = 20
			ws_scheme.column_dimensions["H"].width = 14
			# SHEET 4: Transaction Ledger
			ledger_df.to_excel(writer, sheet_name="Transaction Ledger", index=False)
			ws_ledger = writer.sheets["Transaction Ledger"]
			for cell in ws_ledger[1]:
				cell.font = Font(bold=True)
				cell.fill = header_fill
			for row_idx in range(2, len(ledger_df) + 2):
				ws_ledger[f"E{row_idx}"].number_format = "₹#,##0.00"
				ws_ledger[f"F{row_idx}"].number_format = "₹#,##0.00"
			ws_ledger.column_dimensions["A"].width = 14
			ws_ledger.column_dimensions["B"].width = 18
			ws_ledger.column_dimensions["C"].width = 52
			ws_ledger.column_dimensions["D"].width = 14
			ws_ledger.column_dimensions["E"].width = 18
			ws_ledger.column_dimensions["F"].width = 18

	return {"period": f"{start_date_str} to {val_date_str}", "cas_date": val_date_obj.strftime("%Y%m%d"), "purchases": float(total_purchases), "redemptions": float(total_redemptions), "net_capital": float(net_invested_capital), "current_value": float(current_portfolio_value), "profit": float(true_rupee_profit), "xirr": float(true_xirr) if true_xirr is not None else None, "cumulative_return": float(true_cumulative_return_pct) if true_cumulative_return_pct is not None else None, "schemes": len(scheme_df), "transactions": len(df)}
