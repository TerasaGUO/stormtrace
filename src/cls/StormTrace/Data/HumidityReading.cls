/// A live humidity reading from a warehouse sensor.
///
/// A reading describes the air at the moment it was taken. Twelve hours later it describes
/// weather that already happened, and a stale 90% RH row is exactly what keeps lots sitting
/// in quality hold for no reason. Rule: 12h (DPI-I-393).
Class StormTrace.Data.HumidityReading Extends StormTrace.Persistent.Transient
{

Parameter TRANSIENTRULE As %String = "12h";

Property Zone As %String(MAXLEN = 64) [ Required ];

Property ReadingTime As %String(MAXLEN = 19);

Property Humidity As %Numeric(SCALE = 1);

Property Source As %String(MAXLEN = 64);

Index ZoneTime On (Zone, ReadingTime);

}
