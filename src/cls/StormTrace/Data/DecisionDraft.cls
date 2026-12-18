/// A drafted decision for one order line (SHIP_AS_IS / SWAP_LOT / HOLD_AND_NOTIFY).
///
/// A draft is a recommendation about today's stock and today's weather. If nobody confirms
/// it within 24 hours it must not be replayed as if it were current, so drafts expire after
/// 24h (DPI-I-393). Confirmed decisions are the ones that end up in the signed receipt.
Class StormTrace.Data.DecisionDraft Extends StormTrace.Persistent.Transient
{

Parameter TRANSIENTRULE As %String = "24h";

Property OrderId As %String(MAXLEN = 64) [ Required ];

Property Verdict As %String(MAXLEN = 32);

Property Note As %String(MAXLEN = 255);

Index OrderIdx On OrderId;

}
