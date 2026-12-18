/// StormTrace installer: everything the demo needs that is not just "load classes".
///
/// Called once, from <code>init/920-webapp.script</code>, during the container bootstrap.
/// Kept as a class rather than inline script so the same entry point can be invoked
/// from a terminal, from a test, or from a package installer.
///
/// Idempotent: role, grant and web app are all recreated from scratch.
/// Design notes and the security model: docs/security.md
Class StormTrace.Install
{

/// Create the demo role, grant SQL SELECT on SC_Data, attach the role to UnknownUser
/// and (re)create the anonymous REST application.
ClassMethod Run() As %Status
{
    Set tSC = ..Role()
    If $$$ISERR(tSC) Quit tSC
    Set tSC = ..Grant()
    If $$$ISERR(tSC) Quit tSC
    Set tSC = ..Anonymous()
    If $$$ISERR(tSC) Quit tSC
    Quit ..WebApp()
}

/// The role the demo runs as: SC read/write (dynamic SQL materialises temp routines
/// in SC) plus the system reads %CSP.REST needs for its own metadata.
ClassMethod Role() As %Status
{
    New $namespace
    Set $namespace = "%SYS"
    If ##class(Security.Roles).Exists("StormTraceDemo") {
        Do ##class(Security.Roles).Delete("StormTraceDemo")
    }
    Quit ##class(Security.Roles).Create("StormTraceDemo",
        "StormTrace demo: access for anonymous REST callers",
        "%DB_SC:RW,%DB_IRISSYS:R,%DB_IRISLIB:R,%DB_IRISTEMP:RW", "")
}

/// A database resource is NOT an SQL privilege: table privileges are a separate axis,
/// so without this the API fails with
/// "User UnknownUser is not privileged for the operation".
/// SC_Data is the read-only SCO model; StormTrace_Data holds the transient tables
/// (sensor readings and decision drafts) and therefore needs write privileges too.
ClassMethod Grant() As %Status
{
    New $namespace
    Set $namespace = "SC"
    Set tSC = ..GrantSQL("GRANT SELECT ON SCHEMA SC_Data TO StormTraceDemo")
    If $$$ISERR(tSC) Quit tSC
    Quit ..GrantSQL("GRANT SELECT, INSERT, UPDATE, DELETE ON SCHEMA StormTrace_Data TO StormTraceDemo")
}

ClassMethod GrantSQL(pSQL As %String) As %Status
{
    Set tStmt = ##class(%SQL.Statement).%New()
    Set tSC = tStmt.%Prepare(pSQL)
    If $$$ISERR(tSC) Quit tSC
    Set tRS = tStmt.%Execute()
    If tRS.%SQLCODE < 0 Quit $$$ERROR($$$SQLError, tRS.%SQLCODE, tRS.%Message)
    Quit $$$OK
}

/// Unauthenticated requests execute as UnknownUser, so UnknownUser has to hold the role.
/// Note: you cannot assign a role by writing the string into the user's Roles property --
/// the role must exist first, then the property is set and Modify() is called.
ClassMethod Anonymous() As %Status
{
    New $namespace
    Set $namespace = "%SYS"
    Set tSC = ##class(Security.Users).Get("UnknownUser", .tUser)
    If $$$ISERR(tSC) Quit tSC
    Set tUser("Roles") = "StormTraceDemo"
    Quit ##class(Security.Users).Modify("UnknownUser", .tUser)
}

/// REST application: AutheEnabled=64 means "allow unauthenticated access".
ClassMethod WebApp() As %Status
{
    New $namespace
    Set $namespace = "%SYS"
    If ##class(Security.Applications).Exists("/stormtrace") {
        Do ##class(Security.Applications).Delete("/stormtrace")
    }
    Set tProps("NameSpace") = "SC"
    Set tProps("DispatchClass") = "StormTrace.API"
    Set tProps("Enabled") = 1
    Set tProps("AutheEnabled") = 64
    Set tProps("Type") = 2
    Set tProps("Description") = "StormTrace: humidity hold and release decisions"
    Quit ##class(Security.Applications).Create("/stormtrace", .tProps)
}

}
