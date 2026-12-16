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
<Route Url="/schema" Method="GET" Call="Schema"/>
<Route Url="/counts" Method="GET" Call="Counts"/>
<Route Url="/probe" Method="GET" Call="Probe"/>
<Route Url="/policy" Method="GET" Call="Policy"/>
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

ClassMethod Ui() As %Status
{
    Set tFile = ##class(%Stream.FileCharacter).%New()
    ; The file is UTF-8. Without TranslateTable it is read in the system locale and
    ; every non-ASCII character comes back double-encoded.
    Set tFile.TranslateTable = "UTF8"
    Set tSC = tFile.LinkToFile("/opt/stormtrace/ui/index.html")
    If $$$ISERR(tSC) {
        Set %response.Status = 500
        Write "UI not found"
        Quit $$$OK
    }
    Set %response.ContentType = "text/html"
    Set %response.CharSet = "utf-8"
    Do tFile.Rewind()
    Write tFile.Read(tFile.Size)
    Quit $$$OK
}

}
