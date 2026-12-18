/// StormTrace REST API — thin bridge: routes -> Embedded Python engine -> JSON.
/// Rules and behaviour: docs/rules.md (ruleVersion 2026.12-d0).
Class StormTrace.API Extends %CSP.REST
{

Parameter HandleCorsRequest = 1;

XData UrlMap [ XMLNamespace = "http://www.intersystems.com/urlmap" ]
{
<Routes>
<Route Url="/" Method="GET" Call="Ui"/>
<Route Url="/ui" Method="GET" Call="Ui"/>
<Route Url="/health" Method="GET" Call="Health"/>
<Route Url="/kpi/supplier" Method="GET" Call="SupplierOtd"/>
<Route Url="/lots/next" Method="GET" Call="LotsNext"/>
<Route Url="/packing" Method="GET" Call="Packing"/>
<Route Url="/dashboard" Method="GET" Call="Dashboard"/>
<Route Url="/trace" Method="GET" Call="Trace"/>
<Route Url="/receipt" Method="GET" Call="Receipt"/>
<Route Url="/bi" Method="GET" Call="Bi"/>
<Route Url="/receipt/view" Method="GET" Call="ReceiptView"/>
<Route Url="/schema" Method="GET" Call="Schema"/>
<Route Url="/counts" Method="GET" Call="Counts"/>
<Route Url="/probe" Method="GET" Call="Probe"/>
<Route Url="/policy" Method="GET" Call="Policy"/>
<Route Url="/transient/status" Method="GET" Call="TransientStatus"/>
<Route Url="/transient/rule" Method="GET" Call="TransientRule"/>
<Route Url="/readings" Method="GET" Call="Readings"/>
<Route Url="/readings/add" Method="GET" Call="ReadingsAdd"/>
<Route Url="/drafts" Method="GET" Call="Drafts"/>
<Route Url="/drafts/add" Method="GET" Call="DraftsAdd"/>
<Route Url="/dbg" Method="GET" Call="Dbg"/>
</Routes>
}

/// Re-importing per request is cheap: CPython loads a module only once.
ClassMethod Engine() As %SYS.Python
{
    Quit ##class(%SYS.Python).Import("stormtrace.engine")
}

ClassMethod Param(pName As %String, pDefault As %String = "") As %String
{
    Set tValue = $Get(%request.Data(pName, 1))
    If tValue = "" Quit pDefault
    Quit tValue
}

ClassMethod Json() As %Status
{
    Set %response.ContentType = "application/json"
    Set %response.CharSet = "utf-8"
    Quit $$$OK
}

ClassMethod Dumps(pObj As %SYS.Python) As %String
{
    Quit ##class(%SYS.Python).Import("stormtrace.jsonutil").dumps(pObj)
}

ClassMethod Health() As %Status
{
    Do ..Json()
    Write "{""status"":""ok"",""ruleVersion"":""2026.12-d0"",""namespace"":""SC""}"
    Quit $$$OK
}

ClassMethod SupplierOtd() As %Status
{
    Do ..Json()
    Write ..Dumps(..Engine().supplierOtd(..Param("asOf"), ..Param("basis", "committed")))
    Quit $$$OK
}

ClassMethod LotsNext() As %Status
{
    Do ..Json()
    Set tItem = ..Param("item")
    If tItem = "" {
        Set %response.Status = 400
        Write "{""error"":""item is required""}"
        Quit $$$OK
    }
    Write ..Dumps(..Engine().lotsNext(tItem, ..Param("asOf"), +..Param("minDays", "21")))
    Quit $$$OK
}

ClassMethod Packing() As %Status
{
    Do ..Json()
    Write ..Dumps(..Engine().packing(..Param("asOf"), +..Param("minDays", "21")))
    Quit $$$OK
}

ClassMethod Dashboard() As %Status
{
    Do ..Json()
    Write ..Dumps(..Engine().dashboard(..Param("asOf")))
    Quit $$$OK
}

ClassMethod Trace() As %Status
{
    Do ..Json()
    Write ..Dumps(..Engine().trace(..Param("asOf"), ..Param("zones", "ZONE-CANDY,ZONE-COOKIES"), +..Param("peakRh", "90"), +..Param("hours", "12")))
    Quit $$$OK
}

ClassMethod Receipt() As %Status
{
    Do ..Json()
    Do %response.SetHeader("Content-Disposition", "attachment; filename=stormtrace-receipt.json")
    Write ..Dumps(..Engine().receipt(..Param("asOf"), ..Param("zones", "ZONE-CANDY,ZONE-COOKIES"), +..Param("peakRh", "90"), +..Param("hours", "12")))
    Quit $$$OK
}

ClassMethod Schema() As %Status
{
    Do ..Json()
    Write ..Dumps(..Engine().schema())
    Quit $$$OK
}

ClassMethod Counts() As %Status
{
    Do ..Json()
    Write ..Dumps(..Engine().counts())
    Quit $$$OK
}

ClassMethod Probe() As %Status
{
    Do ..Json()
    Write ..Dumps(..Engine().probe(..Param("q", "")))
    Quit $$$OK
}

ClassMethod Policy() As %Status
{
    Do ..Json()
    Write ..Dumps(..Engine().policy(..Param("asOf"), ..Param("windows", "0,21,35")))
    Quit $$$OK
}

ClassMethod Dbg() As %Status
{
    Do ..Json()
    Write ..Dumps(..Engine().dbgCall(..Param("fn", "trace")))
    Quit $$$OK
}

/// Freshness of transient data (Ideas Portal DPI-I-393). Every row lives under a rule
/// ("12h" for sensor readings, "24h" for decision drafts) and stops counting once it expires.
ClassMethod TransientStatus() As %Status
{
    Do ..Json()
    Write "{""readings"":"_..TransientBlock("StormTrace.Data.HumidityReading")
        _",""drafts"":"_..TransientBlock("StormTrace.Data.DecisionDraft")_"}"
    Quit $$$OK
}

ClassMethod TransientBlock(pClass As %String) As %String
{
    Set tRule = $Parameter(pClass, "TRANSIENTRULE")
    Set tTTL = $classmethod(pClass, "TTLSeconds")
    Quit "{""rule"":"""_tRule_""",""ttlSeconds"":"_tTTL
        _",""live"":"_$classmethod(pClass, "CountLive")
        _",""expired"":"_$classmethod(pClass, "CountExpired")
        _",""nextExpiry"":"""_$classmethod(pClass, "NextExpiry")_"""}"
}

/// Convert a rule into seconds: /transient/rule?expr=1h:10m -> 4200
ClassMethod TransientRule() As %Status
{
    Do ..Json()
    Set tExpr = ..Param("expr", "1h")
    Try {
        Set tSeconds = ##class(StormTrace.Persistent.Transient).RuleSeconds(tExpr)
        Write "{""expr"":"""_tExpr_""",""seconds"":"_tSeconds_"}"
    } Catch tEx {
        Set %response.Status = 400
        Write "{""error"":"""_$ZCONVERT(tEx.DisplayString(), "O", "HTML")_"""}"
    }
    Quit $$$OK
}

/// Live readings only: expired rows are purged first and never returned.
ClassMethod Readings() As %Status
{
    Do ..Json()
    Do ##class(StormTrace.Data.HumidityReading).PurgeExpired()
    Set tStmt = ##class(%SQL.Statement).%New()
    Do tStmt.%Prepare("SELECT Zone, ReadingTime, Humidity, ExpiresAt FROM StormTrace_Data.HumidityReading WHERE ExpiresAt >= ? ORDER BY ReadingTime DESC")
    Set tRS = tStmt.%Execute($ZDT($HOROLOG, 3))
    Set tOut = "", tFirst = 1
    While tRS.%Next() {
        Set tOut = tOut _ $Select(tFirst: "", 1: ",")
        Set tFirst = 0
        Set tOut = tOut _ "{""zone"":"""_tRS.Zone_""",""readingTime"":"""_tRS.ReadingTime
            _""",""humidity"":"_tRS.Humidity_",""expiresAt"":"""_tRS.ExpiresAt_"""}"
    }
    Write $Select(tOut = "": "[]", 1: "["_tOut_"]")
    Quit $$$OK
}

/// Ingest one reading. ageHours backdates it, which is how the tests and the demo show
/// a reading decaying out of the store.
ClassMethod ReadingsAdd() As %Status
{
    Do ..Json()
    Set tReading = ##class(StormTrace.Data.HumidityReading).%New()
    Set tAge = +..Param("ageHours", "0")
    Set tTTL = ##class(StormTrace.Data.HumidityReading).TTLSeconds()
    Set tReading.Zone = ..Param("zone", "ZONE-CANDY")
    Set tReading.Humidity = +..Param("humidity", "90")
    Set tReading.Source = ..Param("source", "manual")
    Set tReading.ReadingTime = ##class(StormTrace.Persistent.Transient).Stamp(-(tAge * 3600))
    ; ExpiresAt is anchored on when the reading was taken, not on when it was uploaded
    Set tReading.ExpiresAt = ##class(StormTrace.Persistent.Transient).Stamp(tTTL - (tAge * 3600))
    Set tSC = tReading.%Save()
    If $$$ISERR(tSC) {
        Set %response.Status = 500
        Write "{""error"":""cannot save reading""}"
        Quit $$$OK
    }
    Write "{""id"":"_tReading.%Id()_",""zone"":"""_tReading.Zone_""",""humidity"":"_tReading.Humidity
        _",""expiresAt"":"""_tReading.ExpiresAt_""",""live"":"_$Select(tReading.ExpiresAt >= $ZDT($HOROLOG, 3): "true", 1: "false")_"}"
    Quit $$$OK
}

ClassMethod Drafts() As %Status
{
    Do ..Json()
    Do ##class(StormTrace.Data.DecisionDraft).PurgeExpired()
    Set tStmt = ##class(%SQL.Statement).%New()
    Do tStmt.%Prepare("SELECT OrderId, Verdict, Note, ExpiresAt FROM StormTrace_Data.DecisionDraft WHERE ExpiresAt >= ? ORDER BY CreatedAt DESC")
    Set tRS = tStmt.%Execute($ZDT($HOROLOG, 3))
    Set tOut = "", tFirst = 1
    While tRS.%Next() {
        Set tOut = tOut _ $Select(tFirst: "", 1: ",")
        Set tFirst = 0
        Set tOut = tOut _ "{""orderId"":"""_tRS.OrderId_""",""verdict"":"""_tRS.Verdict
            _""",""note"":"""_tRS.Note_""",""expiresAt"":"""_tRS.ExpiresAt_"""}"
    }
    Write $Select(tOut = "": "[]", 1: "["_tOut_"]")
    Quit $$$OK
}

ClassMethod DraftsAdd() As %Status
{
    Do ..Json()
    Set tDraft = ##class(StormTrace.Data.DecisionDraft).%New()
    Set tAge = +..Param("ageHours", "0")
    Set tTTL = ##class(StormTrace.Data.DecisionDraft).TTLSeconds()
    Set tDraft.OrderId = ..Param("order", "SO-0001")
    Set tDraft.Verdict = ..Param("verdict", "HOLD_AND_NOTIFY")
    Set tDraft.Note = ..Param("note", "")
    Set tDraft.ExpiresAt = ##class(StormTrace.Persistent.Transient).Stamp(tTTL - (tAge * 3600))
    Set tSC = tDraft.%Save()
    If $$$ISERR(tSC) {
        Set %response.Status = 500
        Write "{""error"":""cannot save draft""}"
        Quit $$$OK
    }
    Write "{""id"":"_tDraft.%Id()_",""orderId"":"""_tDraft.OrderId_""",""verdict"":"""_tDraft.Verdict
        _""",""expiresAt"":"""_tDraft.ExpiresAt_"""}"
    Quit $$$OK
}

ClassMethod Ui() As %Status
{
    Quit ..ServeHtml("/opt/stormtrace/ui/index.html")
}

ClassMethod Bi() As %Status
{
    Do ..Json()
    Write ..Dumps(..Engine().bi(..Param("asOf"), ..Param("zones"),
        ..Param("peakRh", "90"), ..Param("hours", "12")))
    Quit $$$OK
}

ClassMethod ReceiptView() As %Status
{
    Quit ..ServeHtml("/opt/stormtrace/ui/receipt.html")
}

ClassMethod ServeHtml(pPath As %String) As %Status
{
    Set tFile = ##class(%Stream.FileCharacter).%New()
    ; The file is UTF-8. Without TranslateTable it is read in the system locale and
    ; every non-ASCII character comes back double-encoded.
    Set tFile.TranslateTable = "UTF8"
    Set tSC = tFile.LinkToFile(pPath)
    If $$$ISERR(tSC) {
        Set %response.Status = 500
        Write "page not found: " _ pPath
        Quit $$$OK
    }
    Set %response.ContentType = "text/html"
    Set %response.CharSet = "utf-8"
    Do tFile.Rewind()
    Write tFile.Read(tFile.Size)
    Quit $$$OK
}

}
