using System;
using System.IO;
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
    public Planner(DateTime start, DateTime end) {
        Text = "OpsTalX-Konferenz planen";
        Width = 680; Height = 720;
        StartPosition = FormStartPosition.CenterScreen;
        var view = new WebView2 {Dock=DockStyle.Fill};
        var back = new Button {Text="Zurück zur Terminplanung", Dock=DockStyle.Top, Height=36};
        Controls.Add(view); Controls.Add(back);
        string url = Page+"?mode=thunderbird&client=outlook-desktop&state="+state+"&request_id="+state+
                     "&start="+Unix(start)+"&end="+Unix(end);
        Shown += async delegate {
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
                    } catch { if(!IsDisposed) MessageBox.Show("Kein gültiger Konferenzcode empfangen.", "OpsTalX"); }
                };
                back.Click += (s,e) => core.Navigate(url);
                core.Navigate(url);
            } catch {
                if (!IsDisposed) {MessageBox.Show("Bitte die Microsoft Edge WebView2-Laufzeit prüfen.", "OpsTalX"); Close();}
            }
        };
    }
 }
}
