using System;
using System.IO;
using System.Diagnostics;
using System.Threading.Tasks;
using System.Net;
using System.Linq;
using System.Security.Cryptography;
using System.Web.Script.Serialization;
using System.Collections.Generic;
using System.Text.RegularExpressions;
using System.Windows.Forms;
using Microsoft.Web.WebView2.WinForms;
using Microsoft.Web.WebView2.Core;
namespace OpsTalX {
 internal sealed class Planner : Form {
    const string Origin = "https://linx.g3nx.net";
    const string Page = Origin + "/opstalx/calendar/planner";
    readonly string state = Guid.NewGuid().ToString("N");
    internal string Link {get; private set;}
    internal static string CreateLink(string json) {
        var result = new JavaScriptSerializer {MaxJsonLength=4096}.Deserialize<Dictionary<string,object>>(json);
        object code;
        if (result==null || !result.TryGetValue("code",out code) || !(code is string) ||
            !Regex.IsMatch((string)code,@"\A[0-9]{10}\z") || result.ContainsKey("jwt")) return null;
        byte[] key=new byte[32];
        using(var rng=RandomNumberGenerator.Create()) rng.GetBytes(key);
        return "https://talx.opslinx.de/__opstalx_app__/index.html#calendar="+code+"."+
               Convert.ToBase64String(key).TrimEnd('=').Replace('+','-').Replace('/','_');
    }
    static long Unix(DateTime time) {
        return new DateTimeOffset(DateTime.SpecifyKind(time,DateTimeKind.Utc)).ToUnixTimeSeconds();
    }
    sealed class Customer {
        public int id {get;set;}
        public string name {get;set;}
        public override string ToString() {return name;}
    }
    sealed class BookingFailure : Exception {
        internal BookingFailure(int code) : base(FailureText(code)) {}
    }
    internal static string FailureText(int code) {
        switch(code) {
            case 3: return "[TALX-03] Anmeldung abgelaufen. Bitte im OpsLinX-Adressbuch neu anmelden.";
            case 4: return "[TALX-04] Für diesen Kunden fehlt die Konferenzberechtigung.";
            case 5: return "[TALX-05] Das Portal hat die Anfrage abgelehnt. Bitte erneut versuchen.";
            case 7: return "[TALX-07] Ungültige Termindaten. Bitte Beginn und Ende prüfen.";
            case 8: return "[TALX-08] Das Portal hat den angeforderten Eintrag nicht gefunden.";
            case 9: return "[TALX-09] Reservierungskonflikt. Bitte den Termin erneut öffnen.";
            case 10: return "[TALX-10] Zu viele Anfragen. Bitte kurz warten.";
            case 11: return "[TALX-11] Der Konferenzdienst ist vorübergehend nicht verfügbar.";
            case 12: return "[TALX-12] Zeitüberschreitung. Bitte im selben Fenster erneut versuchen.";
            case 13: return "[TALX-13] Die sichere Verbindung zum Portal ist fehlgeschlagen.";
            case 14: return "[TALX-14] Die Portalantwort enthält keine gültigen Konferenzdaten.";
            case 15: return "[TALX-15] Portal nicht erreichbar. Bitte die Netzwerkverbindung prüfen.";
            case 16: return "[TALX-16] Das Buchungsprogramm fehlt. Bitte die OpsLinX-Installation reparieren.";
            default: return "[TALX-06] Buchung fehlgeschlagen. Bitte die OpsLinX-Installation prüfen.";
        }
    }
    static async Task<string> Booking(string args) {
        var binary=Path.Combine(Path.GetDirectoryName(typeof(Planner).Assembly.Location),"OpsTalX.Booking.exe");
        if(!File.Exists(binary)) throw new BookingFailure(16);
        var info=new ProcessStartInfo(binary,args) {UseShellExecute=false,CreateNoWindow=true,
            StandardOutputEncoding=System.Text.Encoding.UTF8,RedirectStandardOutput=true};
        using(var process=Process.Start(info)) {
            string json=await process.StandardOutput.ReadToEndAsync();
            await Task.Run(()=>process.WaitForExit());
            if(process.ExitCode==3 && args=="customers") return null;
            if(process.ExitCode!=0) throw new BookingFailure(process.ExitCode);
            return json;
        }
    }
    public Planner(DateTime start, DateTime end) {
        Text = "OpsTalX-Konferenz planen";
        Width = 680; Height = 720;
        StartPosition = FormStartPosition.CenterScreen;
        var view = new WebView2 {Dock=DockStyle.Fill};
        var back = new Button {Text="Zurück zur Terminplanung", Dock=DockStyle.Top, Height=36};
        Controls.Add(view); Controls.Add(back);
        var status=new Label {Text="OpsLinX-Anmeldung prüfen …",Dock=DockStyle.Fill,Padding=new Padding(20)};
        Controls.Add(status); status.BringToFront(); back.Visible=false;
        string url = Page+"?mode=thunderbird&client=outlook-desktop&state="+state+"&request_id="+state+
                     "&start="+Unix(start)+"&end="+Unix(end);
        Shown += async delegate {
            try {
                var json=await Booking("customers");
                if(IsDisposed) return;
                if(json!=null) {
                    var customers=new JavaScriptSerializer().Deserialize<Customer[]>(json);
                    if(customers.Length==0) {status.Text="[TALX-04] Keine Konferenzberechtigung vorhanden.";return;}
                    var list=new ComboBox {Width=380,DropDownStyle=ComboBoxStyle.DropDownList,DataSource=customers};
                    var reserve=new Button {Text="Konferenz anlegen",AutoSize=true};
                    var note=new Label {AutoSize=true,MaximumSize=new System.Drawing.Size(560,0)};
                    var panel=new FlowLayoutPanel {Dock=DockStyle.Fill,FlowDirection=FlowDirection.TopDown,Padding=new Padding(16)};
                    panel.Controls.Add(new Label {AutoSize=true,Text=DateTime.SpecifyKind(start,DateTimeKind.Utc).ToLocalTime().ToString("g")+" – "+DateTime.SpecifyKind(end,DateTimeKind.Utc).ToLocalTime().ToString("t")});
                    panel.Controls.Add(list);panel.Controls.Add(reserve);panel.Controls.Add(note);
                    Controls.Add(panel);panel.BringToFront();Height=310;
                    reserve.Click+=async (sender,ev)=>{
                        var customer=list.SelectedItem as Customer;
                        if(customer==null || customer.id<=0) return;
                        reserve.Enabled=list.Enabled=false;
                        note.Text="Konferenz wird reserviert …";
                        try {
                            var result=await Booking("reserve "+customer.id+" "+Unix(start)+" "+Unix(end)+" "+state);
                            if(IsDisposed) return;
                            Link=result==null ? null : CreateLink(result);
                            if(Link==null) throw new BookingFailure(14);
                            DialogResult=DialogResult.OK;
                        } catch (Exception ex) {
                            if(!IsDisposed){note.Text=ex is BookingFailure ? ex.Message : FailureText(14);reserve.Enabled=list.Enabled=true;}
                        }
                    };
                    return;
                }
            } catch (Exception ex) {
                if(!IsDisposed)status.Text=ex is BookingFailure ? ex.Message : FailureText(6);
                return;
            }
            status.Visible=false;back.Visible=true;
            try {
                string folder = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),"OpsTalX","OutlookPlanner");
                var options=new CoreWebView2EnvironmentOptions();
                var addresses=await Dns.GetHostAddressesAsync(new Uri(Origin).Host);
                var ip=addresses.FirstOrDefault(x=>x.AddressFamily==System.Net.Sockets.AddressFamily.InterNetwork);
                if(ip!=null && addresses.Length>1)
                    options.AdditionalBrowserArguments="--host-resolver-rules=\"MAP linx.g3nx.net "+ip+"\"";
                var env = await CoreWebView2Environment.CreateAsync(null, folder, options);
                if (IsDisposed) return;
                await view.EnsureCoreWebView2Async(env);
                if (IsDisposed) return;
                var core = view.CoreWebView2;
                core.Settings.AreHostObjectsAllowed = false;
                core.NavigationStarting += (s,e) => {if (!e.Uri.StartsWith(Origin+"/",StringComparison.Ordinal)) e.Cancel=true;};
                core.NewWindowRequested += (s,e) => {
                    e.Handled=true;
                    if (e.Uri.StartsWith(Origin+"/login",StringComparison.Ordinal)) core.Navigate(Origin+"/login");
                };
                core.WebResourceResponseReceived += async (s,e) => {
                    if (IsDisposed || core.Source!=url || e.Request.Uri!=Origin+"/opstalx/calendar/submit" ||
                        e.Request.Method!="POST" || e.Response.StatusCode!=200 || Link!=null) return;
                    try {
                        using(var stream=await e.Response.GetContentAsync())
                        using(var reader=new StreamReader(stream)) {
                            if(IsDisposed || core.Source!=url || Link!=null) return;
                            Link=CreateLink(reader.ReadToEnd());
                            if(Link==null) throw new InvalidDataException();
                            BeginInvoke(new Action(()=>{DialogResult=DialogResult.OK;}));
                        }
                    } catch { if(!IsDisposed) MessageBox.Show(FailureText(14), "OpsTalX"); }
                };
                back.Click += (s,e) => core.Navigate(url);
                core.Navigate(url);
            } catch {
                if (!IsDisposed) {MessageBox.Show("[TALX-17] Das Anmeldefenster konnte nicht geöffnet werden. Bitte Netzwerk und WebView2 prüfen.", "OpsTalX"); Close();}
            }
        };
    }
 }
}
