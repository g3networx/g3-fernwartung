using System;
using System.Runtime.InteropServices;
using System.Windows.Forms;
using Extensibility;
using Microsoft.Office.Core;
[assembly: ComVisible(false)]
[assembly: System.Reflection.AssemblyVersion("1.0.0.0")]
namespace OpsTalX {
 [ComVisible(true), Guid("98A667AA-6CFB-4CC2-80C4-778BFF872F91"),
 ProgId("OpsTalX.Calendar"), ClassInterface(ClassInterfaceType.AutoDispatch)]
 public sealed class Calendar : IDTExtensibility2, IRibbonExtensibility {
    public void OnConnection(object application, ext_ConnectMode mode, object addin, ref Array custom) {}
    public void OnDisconnection(ext_DisconnectMode mode, ref Array custom) {}
    public void OnStartupComplete(ref Array custom) {}
    public void OnAddInsUpdate(ref Array custom) {}
    public void OnBeginShutdown(ref Array custom) {}
    public string GetCustomUI(string ribbonID) {
        if (ribbonID != "Microsoft.Outlook.Appointment") return null;
        return @"<customUI xmlns='http://schemas.microsoft.com/office/2009/07/customui'>
          <ribbon><tabs><tab idMso='TabAppointment'>
          <group id='OpsTalXGroup' label='OpsTalX'>
          <button id='OpsTalXCreate' label='OpsTalX-Konferenz' size='large'
            imageMso='AppointmentColorDialog' onAction='Plan'
            screentip='Videokonferenz anlegen und Beitrittslink einfügen'/>
          </group></tab></tabs></ribbon></customUI>";
    }
    static bool Eligible(dynamic item) {
        return item.Class == 26 && (int)item.MeetingStatus <= 1 &&
               !item.AllDayEvent && !item.IsRecurring && item.Duration > 0 && item.Duration <= 720 &&
               !((string)item.Body ?? "").Contains("talx.opslinx.de/__opstalx_app__") && !((string)item.Body ?? "").Contains("OpsTalX-Konferenz beitreten");
    }
    public void Plan(IRibbonControl control) {
        try {
            dynamic inspector = control.Context;
            dynamic item = inspector.CurrentItem;
            if (!Eligible(item)) {
                MessageBox.Show("Bitte einen einzelnen eigenen Termin bis 12 Stunden ohne vorhandenen OpsTalX-Link wählen.", "OpsTalX");
                return;
            }
            DateTime start = item.StartUTC, end = item.EndUTC;
            using (var dialog = new Planner(start, end)) {
                if (dialog.ShowDialog() != DialogResult.OK) return;
                if (!Eligible(item) || item.StartUTC != start || item.EndUTC != end) {
                    MessageBox.Show("Termin wurde geändert. Bitte erneut planen.", "OpsTalX");
                    return;
                }
                dynamic doc = inspector.WordEditor;
                const string title = "OpsTalX-Konferenz beitreten";
                string link = dialog.Link;
                if ((int)item.BodyFormat == 1) doc.Range(0,0).InsertBefore(title + "\r" + link + "\r\r");
                else {
                    doc.Range(0,0).InsertBefore(title + "\r\r");
                    doc.Hyperlinks.Add(doc.Range(0,title.Length), link);
                }
            }
        } catch (Exception) { MessageBox.Show("Der Termin konnte nicht bearbeitet werden. Bitte prüfen Sie den Termin und die OpsTalX-Installation.", "OpsTalX"); }
    }
 }
}
