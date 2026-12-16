/// Data load: write the 17 CSVs from /stormtrace/dataset into SC_Data via LOAD DATA.
Class StormTrace.Loader Extends %RegisteredObject
{

ClassMethod Run(pDataset As %String = "/stormtrace/dataset") As %Status
{
    Set tMod = ##class(%SYS.Python).Import("stormtrace.loader")
    Write ##class(%SYS.Python).Import("stormtrace.jsonutil").dumps(tMod.loadAll(pDataset)), !
    Quit $$$OK
}

ClassMethod Counts() As %Status
{
    Set tMod = ##class(%SYS.Python).Import("stormtrace.loader")
    Write ##class(%SYS.Python).Import("stormtrace.jsonutil").dumps(tMod.counts()), !
    Quit $$$OK
}

}
