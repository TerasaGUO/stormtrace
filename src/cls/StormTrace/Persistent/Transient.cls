/// Abstract base class for self-expiring ("transient") data.
/// Implements InterSystems Ideas DPI-I-393: a subclass declares
/// <PARAMETER>TRANSIENTRULE</PARAMETER> (for example "12h") and every row it stores
/// carries an ExpiresAt timestamp. PurgeExpired() deletes the rows whose rule has run out.
///
/// Rule syntax: a colon separated list of <number><unit>, where the unit is
/// s (seconds), m (minutes), h (hours) or d (days). "90m", "12h" and "1h:10m" are all valid.
Class StormTrace.Persistent.Transient Extends %Persistent [ Abstract ]
{

/// How long a row of this class stays valid. Subclasses must override it.
Parameter TRANSIENTRULE As %String = "";

/// When the row was created (server local time, second precision).
Property CreatedAt As %String(MAXLEN = 19) [ InitialExpression = {$ZDT($HOROLOG, 3)} ];

/// When the row stops being true. Set on insert from TRANSIENTRULE,
/// stored as "YYYY-MM-DD HH:MM:SS" so plain string comparison orders it correctly.
Property ExpiresAt As %String(MAXLEN = 19);

/// Convert a rule such as "1h:10m" into seconds. Throws on bad input, so a typo in a
/// subclass parameter fails at the first insert instead of silently never expiring.
ClassMethod RuleSeconds(pRule As %String) As %Integer
{
    Set tRule = $ZCONVERT($ZSTRIP(pRule, ">W"), "L")
    If tRule = "" {
        Throw ##class(%Exception.General).%New("StormTrace.Transient: empty transient rule")
    }
    Set tTotal = 0, tParts = 0
    For i = 1:1:$Length(tRule, ":") {
        Set tPart = $Piece(tRule, ":", i)
        If tPart = "" Continue
        Set tUnit = $Extract(tPart, *)
        Set tNumber = $Extract(tPart, 1, *-1)
        If '$IsValidNum(tNumber) {
            Throw ##class(%Exception.General).%New("StormTrace.Transient: '" _ tPart _ "' is not <number><unit>")
        }
        Set tMultiplier = $Case(tUnit, "s": 1, "m": 60, "h": 3600, "d": 86400, : "")
        If tMultiplier = "" {
            Throw ##class(%Exception.General).%New("StormTrace.Transient: unknown unit in '" _ tPart _ "'")
        }
        Set tTotal = tTotal + (tNumber * tMultiplier)
        Set tParts = tParts + 1
    }
    If tParts = 0 {
        Throw ##class(%Exception.General).%New("StormTrace.Transient: no rule parts in '" _ pRule _ "'")
    }
    Quit tTotal
}

/// SQL table name for this class ("StormTrace.Data.HumidityReading" -> "StormTrace_Data.HumidityReading").
ClassMethod SqlTableName() As %String
{
    Set tClass = ..%ClassName(1)
    Quit $Translate($Piece(tClass, ".", 1, *-1), ".", "_") _ "." _ $Piece(tClass, ".", *)
}

/// Seconds this class keeps its rows. Reads the subclass parameter.
ClassMethod TTLSeconds() As %Integer
{
    Quit ..RuleSeconds(..#TRANSIENTRULE)
}

/// Stamp a row on insert: when it expires is a property of the data, not of the caller,
/// so the base class fills it from TRANSIENTRULE (or from the explicit rule passed to %New).
Method %OnBeforeSave(pInsert As %Boolean) As %Status
{
    If pInsert, ..ExpiresAt = "" {
        Set ..ExpiresAt = ..Stamp(..TTLSeconds())
    }
    Quit $$$OK
}

/// "YYYY-MM-DD HH:MM:SS" for now plus an offset in seconds. Done through DATEADD because
/// $ZDT rejects a fractional $HOROLOG, and every rule here is expressed in seconds.
ClassMethod Stamp(pOffsetSeconds As %Integer = 0) As %String
{
    Quit $SYSTEM.SQL.Functions.DATEADD("second", pOffsetSeconds, $ZDT($HOROLOG, 3))
}

/// Delete every row of this class whose rule has run out. Returns the number of rows deleted.
/// Safe to call repeatedly: the second call returns 0.
ClassMethod PurgeExpired() As %Integer
{
    Set tExpired = ..CountExpired()
    If tExpired <= 0 Quit 0
    Set tStmt = ##class(%SQL.Statement).%New()
    Set tSC = tStmt.%Prepare("DELETE FROM " _ ..SqlTableName() _ " WHERE ExpiresAt < ?")
    If $$$ISERR(tSC) Quit -1
    Set tRS = tStmt.%Execute($ZDT($HOROLOG, 3))
    If tRS.%SQLCODE < 0 Quit -1
    Quit tExpired
}

/// Rows still inside their rule window.
ClassMethod CountLive() As %Integer
{
    Quit ..CountWhere("ExpiresAt >= ?")
}

/// Rows whose rule has run out but that have not been purged yet.
ClassMethod CountExpired() As %Integer
{
    Quit ..CountWhere("ExpiresAt < ?")
}

ClassMethod CountWhere(pCondition As %String) As %Integer
{
    Set tStmt = ##class(%SQL.Statement).%New()
    Set tSC = tStmt.%Prepare("SELECT COUNT(*) FROM " _ ..SqlTableName() _ " WHERE " _ pCondition)
    If $$$ISERR(tSC) Quit 0
    Set tRS = tStmt.%Execute($ZDT($HOROLOG, 3))
    If tRS.%SQLCODE < 0 Quit 0
    If 'tRS.%Next() Quit 0
    Quit +tRS.%GetData(1)
}

/// Earliest ExpiresAt among the live rows, so a dashboard can show how fresh the data is.
ClassMethod NextExpiry() As %String
{
    If ..CountLive() = 0 Quit ""
    Set tStmt = ##class(%SQL.Statement).%New()
    Set tSC = tStmt.%Prepare("SELECT MIN(ExpiresAt) AS minExp FROM " _ ..SqlTableName() _ " WHERE ExpiresAt >= ?")
    If $$$ISERR(tSC) Quit ""
    Set tRS = tStmt.%Execute($ZDT($HOROLOG, 3))
    If tRS.%SQLCODE < 0 Quit ""
    If 'tRS.%Next() Quit ""
    Quit tRS.minExp
}

}
