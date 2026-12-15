using System;

using System.Diagnostics;

using System.IO;

using System.Net;

using System.Security.Cryptography;

using System.Threading.Tasks;

using System.Windows.Forms;

using System.Drawing;

using System.Reflection;

using System.ServiceProcess;

using System.Security.AccessControl;

using System.Security.Principal;

using Microsoft.Win32;

using System.Text.RegularExpressions;
using System.Runtime.InteropServices;
using Microsoft.Win32.SafeHandles;

[assembly:AssemblyTitle("g3 OpsLinX Installation")]

[assembly:AssemblyCompany("g3 NetworX UG & Co. KG")]

[assembly:AssemblyVersion("1.5.29.0")]

internal sealed class UpdateBusyException:Exception {
 internal const string Gate="session_gate", Unrecognized="unrecognized_client", Shutdown="client_shutdown", Installer="windows_installer";
 // Reserved for the signed bundle's interactive child processes. Managed updates still use 1618.
 internal const int UnrecognizedBundleExit=61001;
 internal readonly string Reason;
 public UpdateBusyException(string reason=Gate):base(Describe(reason)){Reason=reason;}
 static string Describe(string reason){switch(reason){
  case Gate:return "Update zurückgestellt: Eine Fernwartung oder ein paralleles Update hält die Sitzungssperre. Bitte anschließend erneut versuchen.";
  case Unrecognized:return "Update zurückgestellt: Die installierte Client-Version unterstützt keine überprüfbare Sitzungsfreigabe. Bitte den Client vollständig beenden und erneut versuchen.";
  case Shutdown:return "Update zurückgestellt: Ein Client-Prozess hat die Programmdateien noch nicht freigegeben. Bitte erneut versuchen.";
  case Installer:return "Update zurückgestellt: Der Windows Installer ist durch eine andere Installation belegt.";
  default:return "Update zurückgestellt. Der Grund steht im Installationsprotokoll unter ProgramData.";
 }}
}
internal sealed class UpdateSessionGate:IDisposable {
 readonly FileStream file;
 [StructLayout(LayoutKind.Sequential)]struct Overlapped {public UIntPtr Internal,InternalHigh;public uint Offset,OffsetHigh;public IntPtr Event;}
 [DllImport("kernel32.dll",SetLastError=true)]static extern bool LockFileEx(SafeFileHandle handle,uint flags,uint reserved,uint low,uint high,ref Overlapped overlapped);
 public UpdateSessionGate(string path,bool exclusive=true){
  if((File.GetAttributes(path)&FileAttributes.ReparsePoint)!=0)
   throw new UpdateBusyException(UpdateBusyException.Unrecognized);
  file=new FileStream(path,FileMode.Open,FileAccess.Read,FileShare.ReadWrite);
  var overlap=new Overlapped();
  if(!LockFileEx(file.SafeFileHandle,exclusive?3U:1U,0,1,0,ref overlap)){
   int error=Marshal.GetLastWin32Error();
   file.Dispose();
   if(error==33)throw new UpdateBusyException();
   throw new System.ComponentModel.Win32Exception(error);
  }
 }
 internal static void CheckSessionConflict(string path){
  // A shared lease is compatible with sessions but cannot coexist with an installer.
  using(var probe=new UpdateSessionGate(path,false)){}
 }
 public void Dispose(){file.Dispose();}
}
internal sealed class SetupForm:Form {

 const string Kind="@KIND@", Hash="@HASH@", FileName="@FILE@", Version="@VERSION@", ExeHash="@EXEHASH@", GateDllHashes="@GATE_DLL_HASHES@", ProductCode="@PRODUCTCODE@";
 static readonly string BundleName="@BUNDLE_NAME@", BundleHash="@BUNDLE_HASH@";
 static readonly Uri UpdateOrigin=new Uri("https://linx.g3nx.net/");

 static string AppName {get{return Kind=="host_msi"?"g3Host":"g3Fernwartung";}}

 static string ProductTitle {get{return Kind=="host_msi"?"g3 OpsLinX Host":"g3 OpsLinX";}}

 static string InstalledExe {get{return Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles),AppName,AppName+".exe");}}

 readonly Label status=new Label(); readonly Button start=new Button(); readonly ProgressBar progress=new ProgressBar();bool working;
 readonly Label detail=new Label(),stepLabel=new Label();readonly Timer progressTimer=new Timer();readonly Stopwatch elapsed=new Stopwatch();
 readonly bool bundleUpdate;
 int step;DateTime workerStarted;string workerLog;static Action<int> verifiedFileProgress;

 public SetupForm(int pid) {
  bundleUpdate=pid>0 && BundleName.Length!=0;

  Text=ProductTitle+" – "+(pid>0?"aktualisieren":"Installation");Width=760;Height=350;StartPosition=FormStartPosition.CenterScreen;FormBorderStyle=FormBorderStyle.FixedDialog;MaximizeBox=false;

  BackColor=Color.FromArgb(4,25,37);ForeColor=Color.White;Font=new Font("Segoe UI",11);Icon=Icon.ExtractAssociatedIcon(Application.ExecutablePath);

  status.SetBounds(25,25,690,85);status.Text=Kind=="host_msi"?"Geprüftes Paket für das Host-Modul laden. Der Windows-Dienst wird gestartet; ein Windows-Neustart wird nicht ausgelöst.":"Geprüftes Installationspaket laden und den Client anschließend automatisch öffnen. Ein Windows-Neustart wird nicht ausgelöst.";

  detail.SetBounds(25,115,690,45);detail.ForeColor=Color.FromArgb(165,195,210);
  if(pid==0) status.Text+=" Für Outlook finden Sie nach der Installation im Startmenü „OpsTalX in Outlook einrichten“.";
  progress.SetBounds(25,170,690,22);stepLabel.SetBounds(25,200,690,30);
  start.SetBounds(465,245,250,35);start.Text="Installation starten";start.BackColor=Color.FromArgb(0,180,215);start.ForeColor=BackColor;start.Click+=async(s,e)=>await Install();Controls.AddRange(new Control[]{status,detail,progress,stepLabel,start});
  progressTimer.Interval=1000;progressTimer.Tick+=(s,e)=>RefreshProgress();FormClosed+=(s,e)=>progressTimer.Dispose();

  FormClosing+=(s,e)=>{if(working)e.Cancel=true;};if(pid>0)Shown+=async(s,e)=>await Install();

 }

 static string PackageName(string source){var m=Regex.Match(Path.GetFileName(source),@"kunde_([A-Za-z0-9_-]{32})(?:-host)?-install",RegexOptions.IgnoreCase);return m.Success?(Kind=="host_msi"?"g3-OpsLinX-Host-kunde_":"g3-OpsLinX-kunde_")+m.Groups[1].Value+(Kind=="host_msi"?"-host-install.msi":"-install.msi"):FileName;}

 static string Quote(string s){if(s.IndexOf('"')>=0)throw new InvalidDataException();return "\""+s+"\"";}

 void ShowStep(int number,string message,bool measurable){step=number;status.Text=message;progress.Style=measurable?ProgressBarStyle.Blocks:ProgressBarStyle.Marquee;progress.Value=0;stepLabel.Text="Schritt "+number+" von 5";RefreshProgress();}
 void ShowPercent(int percent,string description){percent=Math.Max(0,Math.Min(100,percent));progress.Value=percent;stepLabel.Text="Schritt "+step+" von 5 · "+percent+" % · "+description;}
 void RefreshProgress(){
  if(!working)return;
  detail.Text="Laufzeit: "+elapsed.Elapsed.ToString(@"mm\:ss");
  if(step!=3||workerLog==null)return;
  string phase=SetupProgress.ReadPhase(workerLog,workerStarted);
  if(phase!=null)status.Text=phase;
  if(elapsed.Elapsed.TotalSeconds>=60)detail.Text+="\nWindows kann für die Prüfung vorhandener Dateien mehrere Minuten benötigen.";
 }
 string HashDownloadedPackage(string path){using(var hash=SHA256.Create())using(var file=File.OpenRead(path)){
  var buffer=new byte[256*1024];long done=0,total=file.Length;int count,last=-1;
  while((count=file.Read(buffer,0,buffer.Length))>0){hash.TransformBlock(buffer,0,count,buffer,0);done+=count;int percent=total==0?100:(int)(done*100/total);if(percent!=last){last=percent;int value=percent;BeginInvoke((Action)(()=>ShowPercent(value,"Paketprüfung")));}}
  hash.TransformFinalBlock(new byte[0],0,0);return BitConverter.ToString(hash.Hash).Replace("-","").ToLowerInvariant();
 }}

 static string Digest(string f){using(var h=SHA256.Create())using(var s=File.OpenRead(f))return BitConverter.ToString(h.ComputeHash(s)).Replace("-","").ToLowerInvariant();}

 static bool SupportsSessionGate(string app,string directory){
  string native=Path.Combine(directory,"librustdesk.dll");
  if(!File.Exists(native)||(File.GetAttributes(directory)&FileAttributes.ReparsePoint)!=0||
     (File.GetAttributes(native)&FileAttributes.ReparsePoint)!=0)return false;
  using(var key=Registry.LocalMachine.OpenSubKey(@"Software\"+app+@"\InstallState\"+app)){
   object protocol=key==null?null:key.GetValue("UpdateSessionGateProtocol");
   object registeredHash=key==null?null:key.GetValue("UpdateSessionGateNativeSha256");
   string registeredDirectory=key==null?null:key.GetValue("InstallLocation") as string;
   bool installedByMsi=key!=null&&Object.Equals(key.GetValue("WindowsInstaller"),1);
   return MatchesSessionGate(protocol,registeredHash,registeredDirectory,installedByMsi,directory,Digest(native));
  }
 }

 static bool MatchesSessionGate(object protocol,object registeredHash,string registeredDirectory,
                                bool installedByMsi,string directory,string nativeHash){
  // Only installations predating the MSI registration use the migration list.
  if(protocol==null&&registeredHash==null)return Array.IndexOf(GateDllHashes.Split(';'),nativeHash)>=0;
  return Object.Equals(protocol,1)&&installedByMsi&&!String.IsNullOrEmpty(registeredDirectory)&&
      String.Equals(registeredDirectory.TrimEnd(Path.DirectorySeparatorChar),directory,StringComparison.OrdinalIgnoreCase)&&
      String.Equals(registeredHash as string,nativeHash,StringComparison.OrdinalIgnoreCase);
 }

 static bool VerifiedInstallation(bool checkService=true){try{
  string folder=Path.GetDirectoryName(InstalledExe)+Path.DirectorySeparatorChar;int count=0;
  using(var stream=Assembly.GetExecutingAssembly().GetManifestResourceStream("g3.payload"))using(var reader=new StreamReader(stream)){
   // The coordination file cannot be read while our exclusive lease is held.
   string line;while((line=reader.ReadLine())!=null){var item=line.Split('\t');if(item.Length!=2)return false;string file=Path.GetFullPath(Path.Combine(folder,item[0].Replace('/',Path.DirectorySeparatorChar)));if(!file.StartsWith(folder,StringComparison.OrdinalIgnoreCase)||!File.Exists(file))return false;if(item[0]!="g3-update-session.lock"&&Digest(file)!=item[1])return false;count++;if(verifiedFileProgress!=null)verifiedFileProgress(count);}
  }
  using(var key=Registry.LocalMachine.OpenSubKey(@"SYSTEM\CurrentControlSet\Control\Session Manager")){var moves=key==null?null:key.GetValue("PendingFileRenameOperations") as string[];if(moves!=null)foreach(string move in moves)if(move.IndexOf(folder,StringComparison.OrdinalIgnoreCase)>=0)return false;}
  if(checkService)using(var svc=new ServiceController(AppName)){if(svc.Status!=ServiceControllerStatus.Running)return false;}
  return count>0;
 }catch{return false;}}
 static void OpenClient(){if(File.Exists(InstalledExe))Process.Start(new ProcessStartInfo(InstalledExe){UseShellExecute=true});}

 async Task Install(){if(working)return;working=true;start.Enabled=false;start.Text="Installation läuft …";workerLog=null;elapsed.Restart();progressTimer.Start();try {

  if(bundleUpdate){
   ShowStep(3,"Windows-Berechtigung bestätigen. Danach wird das gemeinsame Update für OpsLinX und OpsTalX geprüft und installiert …",false);
   var bundleInfo=new ProcessStartInfo(Application.ExecutablePath,"--g3-bundle-interactive"){UseShellExecute=true,Verb="runas"};
   int exit;
   using(var updater=Process.Start(bundleInfo)){await Task.Run(()=>updater.WaitForExit());exit=updater.ExitCode;}
   if(exit==1602){working=false;Close();return;}
   if(exit==UpdateBusyException.UnrecognizedBundleExit)throw new UpdateBusyException(UpdateBusyException.Unrecognized);
   if(exit==1618)throw new InvalidOperationException("Das Update wartet auf das Ende einer Fernwartung, einer Konferenz oder eines anderen Installationsvorgangs.");
   if(exit!=0 && exit!=3010)throw new InvalidOperationException("Das gemeinsame Update konnte nicht abgeschlossen werden (Fehler "+exit+").");
   OpenClient();working=false;progressTimer.Stop();Close();return;
  }

  RequireCompanionProtocol();

  var dir=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),"g3NetworX","Fernwartung","Downloads","setup-"+Guid.NewGuid().ToString("N"));Directory.CreateDirectory(dir);var msi=Path.Combine(dir,PackageName(Application.ExecutablePath));

  ShowStep(1,"Installationspaket wird heruntergeladen …",true);ServicePointManager.SecurityProtocol=SecurityProtocolType.Tls12;

  string packageSignature;
  using(var c=new WebClient()){c.DownloadProgressChanged+=(s,e)=>ShowPercent(e.ProgressPercentage,"Download · "+(e.BytesReceived/1048576.0).ToString("0.0")+" / "+(e.TotalBytesToReceive/1048576.0).ToString("0.0")+" MB");await c.DownloadFileTaskAsync(new Uri("https://rust.g3nx.net/client/releases/"+Version+"/"+Kind),msi);packageSignature=c.ResponseHeaders["X-OpsLinX-Signature"];}

  ShowStep(2,"Heruntergeladenes Paket wird auf Vollständigkeit und Unversehrtheit geprüft …",true);
  if(await Task.Run(()=>HashDownloadedPackage(msi))!=Hash)throw new InvalidDataException("Paketprüfung fehlgeschlagen.");
  if(String.IsNullOrEmpty(packageSignature)||packageSignature.Length>5464)
   throw new InvalidDataException("OpsLinX package signature missing or oversized.");
  await Task.Run(()=>OpsLinXPackageSignature.Verify(msi,FileName,Convert.FromBase64String(packageSignature)));

  ShowStep(3,"Windows-Berechtigung bestätigen. Danach wird die Installation vorbereitet …",false);

  var info=new ProcessStartInfo(Application.ExecutablePath,"--g3-install-interactive "+Quote(msi)){UseShellExecute=true,Verb="runas"};

  // The running GUI remains alive until the worker owns the exclusive session gate.

  workerStarted=DateTime.UtcNow;
  using(var p=Process.Start(info)) {

   workerLog=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.CommonApplicationData),"g3-NetworX-Setup-"+AppName+"-"+Version,"install.log");
   status.Text="Windows bereitet die Installation vor und wartet auf das sichere Sitzungsende …";

   await Task.Run(()=>p.WaitForExit());
   if(p.ExitCode==1602){working=false;Close();return;}
   if(p.ExitCode==1618)throw new UpdateBusyException(ReadBusyReason());if(p.ExitCode!=0&&p.ExitCode!=3010)throw new InvalidOperationException("Installationsfehler "+p.ExitCode+". Protokoll: ProgramData\\g3-NetworX-Setup-"+AppName+"-"+Version+".");

  }

  workerLog=null;ShowStep(4,"Installierte Programmdateien und Dienst werden abschließend geprüft …",true);
  int files=0;using(var stream=Assembly.GetExecutingAssembly().GetManifestResourceStream("g3.payload"))using(var reader=new StreamReader(stream)){while(reader.ReadLine()!=null)files++;}
  int total=files,lastPercent=-1;verifiedFileProgress=count=>{int percent=total==0?0:count*100/total;if(percent!=lastPercent){lastPercent=percent;BeginInvoke((Action)(()=>ShowPercent(percent,"Dateien "+count+" / "+total)));}};
  bool verified;try{verified=await Task.Run(()=>VerifiedInstallation());}finally{verifiedFileProgress=null;}
  if(!verified)throw new InvalidDataException("Installierte Programmdatei stimmt nicht mit dem geprüften Paket überein.");
  ShowStep(5,"Installation abgeschlossen. Der Client wird geöffnet …",true);ShowPercent(100,"Abgeschlossen");OpenClient();working=false;progressTimer.Stop();Close();

 }catch(Exception ex){working=false;progressTimer.Stop();workerLog=null;progress.Style=ProgressBarStyle.Blocks;status.Text="Update nicht abgeschlossen. "+ex.Message;detail.Text="Laufzeit: "+elapsed.Elapsed.ToString(@"mm\:ss");start.Enabled=true;start.Text="Erneut versuchen";}}
 string ReadBusyReason(){try{
  var path=Path.Combine(Path.GetDirectoryName(workerLog),"result.txt");
  const string prefix="deferred_update: ";
  if(File.GetLastWriteTimeUtc(path)<workerStarted)return null;
  var line=File.ReadAllText(path);
  return line.StartsWith(prefix,StringComparison.Ordinal)?line.Substring(prefix.Length):null;
 }catch(IOException){return null;}catch(UnauthorizedAccessException){return null;}}
 static void RequireCompanionProtocol(){
  if(Kind!="host_msi")return;
  using(var key=Registry.LocalMachine.OpenSubKey(@"Software\g3Fernwartung\InstallState\g3Fernwartung")){
   if(key!=null&&Convert.ToInt32(key.GetValue("WindowsInstaller",0))==1&&Convert.ToInt32(key.GetValue("SharedDeviceIdentityProtocol",0))!=1)
    throw new InvalidOperationException("Bitte zuerst den FullClient auf die Version mit gemeinsamer Geräte-ID aktualisieren. Die vorhandene Host-ID bleibt erhalten.");
  }
 }
 sealed class Companion:IDisposable {
  UpdateSessionGate gate;readonly string exe, app;bool stopped;
  public Companion(bool disconnect){
   if(Kind!="host_msi"&&!disconnect)return;
   RequireCompanionProtocol();
   app=Kind=="host_msi"?"g3Fernwartung":"g3Host";
   using(var key=Registry.LocalMachine.OpenSubKey(@"Software\"+app+@"\InstallState\"+app)){
    if(key==null||Convert.ToInt32(key.GetValue("WindowsInstaller",0))!=1)return;
    if(app=="g3Host"&&Convert.ToInt32(key.GetValue("SharedDeviceIdentityProtocol",0))!=1)return;
    exe=Path.Combine(Convert.ToString(key.GetValue("InstallLocation")),app+".exe");
    string root=Path.GetDirectoryName(exe);
    if(!SupportsSessionGate(app,root))throw new UpdateBusyException(UpdateBusyException.Unrecognized);
    GatePath=Path.Combine(root,"g3-update-session.lock");
   }
  }
  public string GatePath {get;private set;}
  public void Acquire(){
   if(GatePath==null||gate!=null)return;
   gate=new UpdateSessionGate(GatePath);
   if(!SupportsSessionGate(app,Path.GetDirectoryName(exe)))
    throw new UpdateBusyException(UpdateBusyException.Unrecognized);
  }
  public void ValidateService(){if(GatePath!=null)ValidateServicePath(app,exe,true);}
  public void Suspend(bool disconnect=false){
   if(GatePath==null)return;
   ValidateService();
   StopService(app,ref stopped);
   ReleaseInstalledProcesses(gate, InstalledPaths(app,exe), true, disconnect);
  }
  static void PlainDirectory(string path){for(var dir=new DirectoryInfo(path);dir!=null;dir=dir.Parent)if(dir.Exists&&(dir.Attributes&FileAttributes.ReparsePoint)!=0)throw new InvalidDataException("Konfigurationspfad darf keine Umleitung enthalten.");}
  public void InitializeNewHostProfile(){
   if(gate==null)return;
   string profiles=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.Windows),@"ServiceProfiles\LocalService\AppData\Roaming");
   string source=Path.Combine(profiles,@"g3Fernwartung\config"),target=Path.Combine(profiles,@"g3Host\config");
   PlainDirectory(source);PlainDirectory(target);
   if(File.Exists(Path.Combine(target,"g3Host.toml")))return;
   if(Directory.Exists(target)&&Directory.GetFiles(target).Length!=0)throw new InvalidDataException("Vorhandene Host-Konfiguration ist unvollständig; keine automatische Überschreibung.");
   if(!File.Exists(Path.Combine(source,"g3Fernwartung.toml")))throw new InvalidDataException("Vorhandene FullClient-Identität konnte nicht sicher übernommen werden.");
   var security=new DirectorySecurity();security.SetAccessRuleProtection(true,false);security.SetOwner(new SecurityIdentifier(WellKnownSidType.BuiltinAdministratorsSid,null));
   foreach(var sid in new[]{WellKnownSidType.LocalSystemSid,WellKnownSidType.BuiltinAdministratorsSid})security.AddAccessRule(new FileSystemAccessRule(new SecurityIdentifier(sid,null),FileSystemRights.FullControl,InheritanceFlags.ContainerInherit|InheritanceFlags.ObjectInherit,PropagationFlags.None,AccessControlType.Allow));
   Directory.CreateDirectory(target);Directory.SetAccessControl(target,security);
   foreach(string suffix in new[]{"","2"}){
    string input=Path.Combine(source,"g3Fernwartung"+suffix+".toml"),output=Path.Combine(target,"g3Host"+suffix+".toml");
    if(!File.Exists(input))continue;
    if((File.GetAttributes(input)&FileAttributes.ReparsePoint)!=0||new FileInfo(input).Length>4*1024*1024)throw new InvalidDataException("FullClient-Konfiguration konnte nicht sicher gelesen werden.");
    File.Copy(input,output,false);File.SetAttributes(output,FileAttributes.Normal);
   }
  }
  public void Restore(){if(!stopped)return;using(var service=new ServiceController(app)){if(service.Status==ServiceControllerStatus.Stopped)service.Start();service.WaitForStatus(ServiceControllerStatus.Running,TimeSpan.FromSeconds(40));stopped=false;}}
  public void Dispose(){try{Restore();}finally{if(gate!=null)gate.Dispose();}}
 }
 [DllImport("kernel32.dll",SetLastError=true)]static extern IntPtr OpenProcess(uint access,bool inherit,int pid);
 [DllImport("kernel32.dll",SetLastError=true)]static extern uint WaitForSingleObject(IntPtr handle,uint milliseconds);
 [DllImport("kernel32.dll")]static extern bool CloseHandle(IntPtr handle);
 [DllImport("kernel32.dll",SetLastError=true,CharSet=CharSet.Unicode)]
 static extern bool QueryFullProcessImageName(IntPtr handle,uint flags,System.Text.StringBuilder path,ref int length);
 [DllImport("kernel32.dll",SetLastError=true)]static extern bool TerminateProcess(IntPtr handle,uint exitCode);
 internal static bool ProcessCouldBeActive(int pid){
  // Windows can enumerate a terminated process while another handle retains it.
  // Wait for the process signal, which is independent of the exit code.
  IntPtr handle=OpenProcess(0x00100000,false,pid);if(handle==IntPtr.Zero)return true;
  try{return WaitForSingleObject(handle,0)!=0;}
  finally{CloseHandle(handle);}
 }
 static bool OwnProcessesRemain(){foreach(string name in Kind=="host_msi"?new[]{AppName,"g3Host-ui"}:new[]{AppName}){var processes=Process.GetProcessesByName(name);try{foreach(var p in processes)if(ProcessCouldBeActive(p.Id))return true;}finally{foreach(var p in processes)p.Dispose();}}return false;}

 // Inspect and, if necessary, stop the exact executable using the same process
 // handle. The exclusive lease must cover both shutdown and MSI installation.
 internal static bool InstalledProcessRemains(int pid, string expectedPath, bool stop) {
  const uint synchronize = 0x00100000, query = 0x1000, terminate = 1;
  IntPtr handle = OpenProcess(synchronize | query | (stop ? terminate : 0), false, pid);
  if (handle == IntPtr.Zero)
   return Marshal.GetLastWin32Error() != 87; // ERROR_INVALID_PARAMETER: PID no longer exists.
  try {
   if (WaitForSingleObject(handle, 0) == 0) return false;
   var path = new System.Text.StringBuilder(32768);
   int length = path.Capacity;
   if (!QueryFullProcessImageName(handle, 0, path, ref length))
    return WaitForSingleObject(handle, 0) != 0;
   if (!String.Equals(path.ToString(), expectedPath, StringComparison.OrdinalIgnoreCase))
    return false;
   if (stop && TerminateProcess(handle, 0)) return WaitForSingleObject(handle, 1000) != 0;
   return WaitForSingleObject(handle, 0) != 0;
  } finally { CloseHandle(handle); }
 }

 static bool InstalledProcessesRemain(string[] paths, bool stop) {
  bool remaining = false;
  foreach (string path in paths) {
   var processes = Process.GetProcessesByName(Path.GetFileNameWithoutExtension(path));
   try {
    foreach (var process in processes)
     remaining |= InstalledProcessRemains(process.Id, path, stop);
   } finally { foreach (var process in processes) process.Dispose(); }
  }
  return remaining;
 }

 static void ReleaseInstalledProcesses(UpdateSessionGate gate, string[] paths, bool compatible, bool disconnect=false) {
  if (gate == null && !disconnect) throw new InvalidOperationException("Sitzungssperre fehlt.");
  var grace = Stopwatch.StartNew();
  while (InstalledProcessesRemain(paths, false) && grace.Elapsed < TimeSpan.FromSeconds(5))
   System.Threading.Thread.Sleep(250);
  if (compatible) InstalledProcessesRemain(paths, true);
  var deadline = Stopwatch.StartNew();
  while (InstalledProcessesRemain(paths, false)) {
   if (deadline.Elapsed >= TimeSpan.FromSeconds(10))
    throw new UpdateBusyException(UpdateBusyException.Shutdown);
   System.Threading.Thread.Sleep(250);
  }
 }
 static string[] InstalledPaths(string app,string exe){
  return app=="g3Host"?new[]{exe,Path.Combine(Path.GetDirectoryName(exe),"g3Host-ui.exe")}:new[]{exe};
 }
 static void ValidateServicePath(string app,string exe,bool required){
  using(var key=Registry.LocalMachine.OpenSubKey(@"SYSTEM\CurrentControlSet\Services\"+app)){
   if(key==null&&!required)return;
   if(key!=null&&Convert.ToString(key.GetValue("ImagePath")).StartsWith(Quote(exe)+" ",StringComparison.OrdinalIgnoreCase))return;
   throw new InvalidDataException("Dienstpfad stimmt nicht mit der geprüften Installation überein: "+app);
  }
 }
 static void StopService(string app,ref bool stopped){
  using(var key=Registry.LocalMachine.OpenSubKey(@"SYSTEM\CurrentControlSet\Services\"+app)){
   if(key==null)return;
   using(var service=new ServiceController(app)){
    if(service.Status==ServiceControllerStatus.Stopped)return;
    service.Stop();stopped=true;service.WaitForStatus(ServiceControllerStatus.Stopped,TimeSpan.FromSeconds(40));
   }
  }
 }
 static void AcquireGates(string gatePath,ref UpdateSessionGate gate,Companion companion,out string blockedPath){
  blockedPath=gatePath;
  if(gate==null)gate=new UpdateSessionGate(gatePath);
  blockedPath=companion.GatePath;
  companion.Acquire();
 }
 static int Worker(string source,bool interactive,bool bundleDiagnostics){var root=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.CommonApplicationData),"g3-NetworX-Setup-"+AppName+"-"+Version);UpdateSessionGate gate=null;Companion companion=null;bool stoppedByUs=false;try {

  if(Directory.Exists(root)&&(File.GetAttributes(root)&FileAttributes.ReparsePoint)!=0)return 13;Directory.CreateDirectory(root);var acl=new DirectorySecurity();acl.SetAccessRuleProtection(true,false);acl.SetOwner(new SecurityIdentifier(WellKnownSidType.BuiltinAdministratorsSid,null));

  foreach(var id in new[]{WellKnownSidType.LocalSystemSid,WellKnownSidType.BuiltinAdministratorsSid})acl.AddAccessRule(new FileSystemAccessRule(new SecurityIdentifier(id,null),FileSystemRights.FullControl,InheritanceFlags.ContainerInherit|InheritanceFlags.ObjectInherit,PropagationFlags.None,AccessControlType.Allow));

  acl.AddAccessRule(new FileSystemAccessRule(new SecurityIdentifier(WellKnownSidType.BuiltinUsersSid,null),FileSystemRights.ReadAndExecute,InheritanceFlags.ContainerInherit|InheritanceFlags.ObjectInherit,PropagationFlags.None,AccessControlType.Allow));Directory.SetAccessControl(root,acl);

  var msi=Path.Combine(root,PackageName(source));string staged=Path.Combine(root,"candidate-"+Guid.NewGuid().ToString("N")+".msi");File.Copy(source,staged,false);if(Digest(staged)!=Hash){File.Delete(staged);return 13;}if(File.Exists(msi))File.Replace(staged,msi,null);else File.Move(staged,msi);

  string installDirectory=Path.GetDirectoryName(InstalledExe);
  string gatePath=Path.Combine(installDirectory,"g3-update-session.lock");
  bool compatible=SupportsSessionGate(AppName,installDirectory);
  bool hasGate=File.Exists(gatePath);
  if((!hasGate||!compatible)&&OwnProcessesRemain())throw new UpdateBusyException(UpdateBusyException.Unrecognized);
  if(!hasGate){
   // Legacy clients cannot prove absence of sessions. Never shut them down.
   if(OwnProcessesRemain())throw new UpdateBusyException(UpdateBusyException.Unrecognized);
   Directory.CreateDirectory(Path.GetDirectoryName(gatePath));
   using(var f=new FileStream(gatePath,FileMode.CreateNew,FileAccess.Write,FileShare.None)){f.Flush();}
  }
  companion=new Companion(false);
  var installedPaths=InstalledPaths(AppName,InstalledExe);
  ValidateServicePath(AppName,InstalledExe,false);
  string blockedPath=null;
  try{
   AcquireGates(gatePath,ref gate,companion,out blockedPath);
  }catch(UpdateBusyException ex){
   if(ex.Reason!=UpdateBusyException.Gate||!interactive||!compatible||blockedPath==null)throw;
   if(gate!=null){gate.Dispose();gate=null;}
   UpdateSessionGate.CheckSessionConflict(blockedPath);
   if(MessageBox.Show("Laufende Fernwartungssitzungen für das Update trennen?",ProductTitle,
      MessageBoxButtons.YesNo,MessageBoxIcon.Warning,MessageBoxDefaultButton.Button2)!=DialogResult.Yes)return 1602;
   companion.Dispose();
   companion=new Companion(true);
   companion.ValidateService();
   // If the sessions ended during confirmation, the regular shutdown can take over.
   try{AcquireGates(gatePath,ref gate,companion,out blockedPath);}
   catch(UpdateBusyException ex2){
    if(ex2.Reason!=UpdateBusyException.Gate)throw;
    if(!SupportsSessionGate(AppName,installDirectory))throw new UpdateBusyException(UpdateBusyException.Unrecognized);
    UpdateSessionGate.CheckSessionConflict(blockedPath);
    companion.Suspend(true);
    StopService(AppName,ref stoppedByUs);
    ReleaseInstalledProcesses(gate,installedPaths,true,true);
    AcquireGates(gatePath,ref gate,companion,out blockedPath);
   }
  }
  if(compatible&&!SupportsSessionGate(AppName,installDirectory))throw new UpdateBusyException(UpdateBusyException.Unrecognized);
  if(!compatible&&OwnProcessesRemain())throw new UpdateBusyException(UpdateBusyException.Unrecognized);
  companion.Suspend();companion.InitializeNewHostProfile();
  // Native GUI/tray processes exit voluntarily only while this exclusive
  // lease is held. Incoming/outgoing session acquisition is now blocked.
  if(!stoppedByUs)StopService(AppName,ref stoppedByUs);
  ReleaseInstalledProcesses(gate, installedPaths, hasGate && compatible);

  bool repair=String.Equals(Convert.ToString(Registry.GetValue(@"HKEY_LOCAL_MACHINE\SOFTWARE\"+AppName+@"\InstallState\"+AppName,"MsiProductCode",null)),ProductCode,StringComparison.OrdinalIgnoreCase);
  var info=new ProcessStartInfo(Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.System),"msiexec.exe"),"/i "+Quote(msi)+" /qn "+(repair?"REINSTALL=ALL REINSTALLMODE=vamus ":"")+"REBOOT=ReallySuppress /norestart MSIRESTARTMANAGERCONTROL=Disable G3_BOOTSTRAP_CLOSED=1 /l*vx! "+Quote(Path.Combine(root,"install.log"))){UseShellExecute=false,CreateNoWindow=true};using(var p=Process.Start(info)){p.WaitForExit();int code=p.ExitCode;if(code==1618)throw new UpdateBusyException(UpdateBusyException.Installer);bool ready=false;if((code==0||code==3010)&&VerifiedInstallation(false)){using(var svc=new ServiceController(AppName)){if(svc.Status==ServiceControllerStatus.Stopped)svc.Start();svc.WaitForStatus(ServiceControllerStatus.Running,TimeSpan.FromSeconds(40));}ready=VerifiedInstallation();}companion.Restore();File.WriteAllText(Path.Combine(root,"result.txt"),"msi_exit="+code+";product_ready="+ready);return ready?code:1603;}

 }catch(UpdateBusyException ex){try{File.WriteAllText(Path.Combine(root,"result.txt"),"deferred_update: "+ex.Reason);}catch{}return bundleDiagnostics&&ex.Reason==UpdateBusyException.Unrecognized?UpdateBusyException.UnrecognizedBundleExit:1618;}catch(Exception ex){try{File.WriteAllText(Path.Combine(root,"update-error.txt"),ex.ToString());}catch{}return 1603;}finally{if(stoppedByUs)try{using(var svc=new ServiceController(AppName)){if(svc.Status==ServiceControllerStatus.Stopped)svc.Start();}}catch{}try{if(companion!=null)companion.Dispose();}catch(Exception ex){try{File.WriteAllText(Path.Combine(root,"companion-restore-error.txt"),ex.ToString());}catch{}}if(gate!=null)gate.Dispose();}}

 static int UninstallWorker() {
  var installDirectory = Path.GetDirectoryName(InstalledExe);
  var gatePath = Path.Combine(installDirectory, "g3-update-session.lock");
  var statePath = @"HKEY_LOCAL_MACHINE\SOFTWARE\" + AppName + @"\InstallState\" + AppName;
  var registeredCode = Registry.GetValue(statePath, "MsiProductCode", null) as string;
  var registeredDirectory = Registry.GetValue(statePath, "InstallLocation", "") as string;
  Guid product;
  if (!Guid.TryParseExact(registeredCode, "B", out product)
      || !String.Equals(registeredCode, ProductCode, StringComparison.OrdinalIgnoreCase)
      || String.IsNullOrEmpty(registeredDirectory)
      || !String.Equals(registeredDirectory.TrimEnd(Path.DirectorySeparatorChar), installDirectory, StringComparison.OrdinalIgnoreCase)
      || !File.Exists(InstalledExe) || !File.Exists(gatePath)
      || !SupportsSessionGate(AppName,installDirectory))
   return 1618;

  using (var gate = new UpdateSessionGate(gatePath)) {
   if (!String.Equals(Registry.GetValue(statePath, "MsiProductCode", null) as string, registeredCode, StringComparison.OrdinalIgnoreCase)
       || !SupportsSessionGate(AppName,installDirectory))
    return 1618;
   using (var key = Registry.LocalMachine.OpenSubKey(@"SYSTEM\CurrentControlSet\Services\" + AppName)) {
    var image = key == null ? "" : key.GetValue("ImagePath", "") as string;
    if (String.IsNullOrEmpty(image) || !image.StartsWith(Quote(InstalledExe) + " ", StringComparison.OrdinalIgnoreCase))
     return 1618;
   }
   bool restore = false;
   try {
    using (var service = new ServiceController(AppName)) {
     if (service.Status == ServiceControllerStatus.Running) {
      restore = true;
      service.Stop();
      service.WaitForStatus(ServiceControllerStatus.Stopped, TimeSpan.FromSeconds(40));
     } else if (service.Status != ServiceControllerStatus.Stopped) {
      return 1618;
     }
    }
    var paths = Kind == "host_msi" ? new[]{InstalledExe, Path.Combine(installDirectory, "g3Host-ui.exe")} : new[]{InstalledExe};
    ReleaseInstalledProcesses(gate, paths, false);
    var info = new ProcessStartInfo(
     Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.System), "msiexec.exe"),
     "/x " + product.ToString("B") + " /qn REBOOT=ReallySuppress /norestart MSIRESTARTMANAGERCONTROL=Disable") {
      UseShellExecute = false, CreateNoWindow = true
    };
    using (var process = Process.Start(info)) {
     process.WaitForExit();
     if (process.ExitCode != 0 && process.ExitCode != 3010)
      return process.ExitCode;
     return File.Exists(InstalledExe) || Registry.GetValue(statePath, "MsiProductCode", null) != null
      ? 1603 : process.ExitCode;
    }
   } finally {
    if (restore && File.Exists(InstalledExe)) {
     using (var service = new ServiceController(AppName)) {
      service.Refresh();
      if (service.Status == ServiceControllerStatus.Stopped) service.Start();
      service.WaitForStatus(ServiceControllerStatus.Running, TimeSpan.FromSeconds(40));
     }
    }
   }
  }
 }

 internal static int ApplyBundle(Uri origin,bool interactive){
  if(BundleName.Length==0)return 87;
  string folder=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.CommonApplicationData),"g3-Bundle-Download-"+Guid.NewGuid().ToString("N"));
  var acl=new DirectorySecurity();
  acl.SetAccessRuleProtection(true,false);
  acl.SetOwner(new SecurityIdentifier(WellKnownSidType.BuiltinAdministratorsSid,null));
  foreach(var sid in new[]{WellKnownSidType.BuiltinAdministratorsSid,WellKnownSidType.LocalSystemSid})
   acl.AddAccessRule(new FileSystemAccessRule(new SecurityIdentifier(sid,null),FileSystemRights.FullControl,InheritanceFlags.ContainerInherit|InheritanceFlags.ObjectInherit,PropagationFlags.None,AccessControlType.Allow));
  string path=Path.Combine(folder,BundleName);
  try{
   Directory.CreateDirectory(folder,acl);
   if((File.GetAttributes(folder)&FileAttributes.ReparsePoint)!=0)return 13;
   const int maxSize=150*1024*1024;
   ServicePointManager.SecurityProtocol=SecurityProtocolType.Tls12;
   var request=(HttpWebRequest)WebRequest.Create(new Uri(origin,"client/releases/"+Version+"/"+(Kind=="host_msi"?"host_bundle":"windows_bundle")));
   request.AllowAutoRedirect=false;
   request.Timeout=20000;
   request.ReadWriteTimeout=20000;
   string signature;
   using(var response=(HttpWebResponse)request.GetResponse()){
    if(response.StatusCode!=HttpStatusCode.OK || response.ContentLength<=0 || response.ContentLength>maxSize)return 13;
    signature=response.Headers["X-OpsLinX-Signature"];
    if(String.IsNullOrEmpty(signature) || signature.Length>5464)return 13;
    using(var input=response.GetResponseStream())using(var output=new FileStream(path,FileMode.CreateNew,FileAccess.Write,FileShare.None)){
     var buffer=new byte[65536];
     int total=0,count;
     while((count=input.Read(buffer,0,buffer.Length))>0){
      total+=count;if(total>response.ContentLength)return 13;
      output.Write(buffer,0,count);
     }
     if(total!=response.ContentLength)return 13;
    }
   }
   if(Digest(path)!=BundleHash)return 13;
   OpsLinXPackageSignature.Verify(path,BundleName,Convert.FromBase64String(signature));
   using(var process=Process.Start(new ProcessStartInfo(path,interactive?"--interactive":"--quiet"){UseShellExecute=false,CreateNoWindow=true})){
    process.WaitForExit();return process.ExitCode;
   }
  }catch(Exception error){Console.Error.WriteLine(error.Message);return 1603;}
  finally{
   // Windows security scanners can briefly hold the executable after it exits.
   for(int attempt=0;attempt<5;attempt++){
    try{
     if(Directory.Exists(folder) && (File.GetAttributes(folder)&FileAttributes.ReparsePoint)==0){
      File.Delete(path);Directory.Delete(folder);
     }
     break;
    }catch(IOException){
     if(attempt<4)System.Threading.Thread.Sleep(250);
    }catch(UnauthorizedAccessException){break;}
   }
  }
 }

 [STAThread]static int Main(string[] args){
  bool uninstall = args.Length == 1 && args[0] == "--g3-uninstall-worker";
  if (uninstall && !WindowsIdentity.GetCurrent().IsSystem) return 740;
  bool bundleDiagnostics=args.Length==3&&args[0]=="--g3-install-interactive"&&args[2]=="--bundle-diagnostics";
  bool interactive=bundleDiagnostics||(args.Length==2&&args[0]=="--g3-install-interactive");
  bool worker=interactive||(args.Length==2&&args[0]=="--g3-install-worker");
  bool bundleInteractive=args.Length==1&&args[0]=="--g3-bundle-interactive";
  if((worker||bundleInteractive)&&!new WindowsPrincipal(WindowsIdentity.GetCurrent()).IsInRole(WindowsBuiltInRole.Administrator))return 740;
  if((interactive||bundleInteractive)&&(WindowsIdentity.GetCurrent().IsSystem||!Environment.UserInteractive||Process.GetCurrentProcess().SessionId==0))return 740;
  if(bundleInteractive)return ApplyBundle(UpdateOrigin,true);
  // Older management workers call the verified release launcher with the standalone MSI.
  if(worker&&!interactive&&BundleName.Length!=0&&WindowsIdentity.GetCurrent().IsSystem){
   if(!String.Equals(Path.GetFileName(args[1]),FileName,StringComparison.OrdinalIgnoreCase)||!File.Exists(args[1])||Digest(args[1])!=Hash)return 13;
   return ApplyBundle(UpdateOrigin,false);
  }
  // Both locks span Windows sessions. The launcher must not block its own elevated worker.
  string mutexName=@"Global\g3NetworX.OpsLinX.Setup."+((worker||uninstall)?"Worker":"Launcher");
  using(var instance=new SetupInstance(mutexName,worker||uninstall)){
   if(!instance.Acquired)return 1618;
   if(uninstall) {
    try { return UninstallWorker(); }
    catch(UpdateBusyException) { return 1618; }
    catch(Exception error) { Console.Error.WriteLine(error.Message); return 1603; }
   }
   if(worker)return Worker(args[1],interactive,bundleDiagnostics);
   int pid=0;
   if(args.Length==2&&args[0]=="--g3-wait-pid")int.TryParse(args[1],out pid);
   Application.EnableVisualStyles();
   Application.SetCompatibleTextRenderingDefault(false);
   Application.Run(new SetupForm(pid));
   return 0;
  }
 }

}

internal sealed class SetupInstance:IDisposable {
 readonly System.Threading.Mutex mutex;
 public bool Acquired {get;private set;}

 public SetupInstance(string name,bool worker){
  var security=new MutexSecurity();
  foreach(var account in new[]{WellKnownSidType.BuiltinAdministratorsSid,WellKnownSidType.LocalSystemSid})
   security.AddAccessRule(new MutexAccessRule(new SecurityIdentifier(account,null),MutexRights.FullControl,AccessControlType.Allow));
  if(!worker)
   security.AddAccessRule(new MutexAccessRule(new SecurityIdentifier(WellKnownSidType.AuthenticatedUserSid,null),MutexRights.Synchronize|MutexRights.Modify,AccessControlType.Allow));
  bool created;
  mutex=new System.Threading.Mutex(false,name,out created,security);
  try{Acquired=mutex.WaitOne(0);}
  catch(System.Threading.AbandonedMutexException){Acquired=true;}
 }

 public void Dispose(){
  if(Acquired)mutex.ReleaseMutex();
  mutex.Dispose();
 }
}

internal static class SetupProgress {
 public static string Phase(string text){
  string result=null;
  foreach(Match match in Regex.Matches(text,@"(?m)^(?:Aktion gestartet um|Action start) \d\d:\d\d:\d\d: ([A-Za-z0-9_]+)\.")){
   switch(match.Groups[1].Value){
    case "FindRelatedProducts":case "AppSearch":case "LaunchConditions":result="Windows prüft die vorhandene Installation und die Voraussetzungen …";break;
    case "CostInitialize":case "FileCost":case "CostFinalize":result="Windows prüft Speicherplatz und benötigte Programmdateien …";break;
    case "InstallValidate":result="Windows prüft vorhandene Dateien und deren Verwendung. Dieser Schritt kann mehrere Minuten dauern …";break;
    case "RemoveExistingProducts":case "RemoveFiles":result="Die bisherige Programmversion wird geordnet ersetzt …";break;
    case "InstallInitialize":case "ProcessComponents":result="Windows bereitet die Programmdateien vor …";break;
    case "InstallFiles":result="Neue Programmdateien werden kopiert …";break;
    case "WriteRegistryValues":case "RegisterProduct":case "PublishFeatures":case "PublishProduct":result="Windows registriert die neue Programmversion …";break;
    case "InstallServices":case "ExecServiceConfig":result="Der Client-Dienst wird eingerichtet …";break;
    case "StartServices":result="Der Client-Dienst wird gestartet …";break;
    case "InstallFinalize":result="Windows schließt die Installation ab und bestätigt die Änderungen …";break;
   }
  }
  return result;
 }
 public static string ReadPhase(string path,DateTime started){try{
  string folder=Path.GetDirectoryName(path);
  if(!Directory.Exists(folder)||(File.GetAttributes(folder)&FileAttributes.ReparsePoint)!=0||!File.Exists(path)||File.GetLastWriteTimeUtc(path)<started)return null;
  using(var file=new FileStream(path,FileMode.Open,FileAccess.Read,FileShare.ReadWrite|FileShare.Delete)){
   int first=file.ReadByte(),second=file.ReadByte();bool unicode=first==255&&second==254;
   long offset=Math.Max(unicode?2:0,file.Length-65536);if(unicode&&offset%2!=0)offset++;
   file.Position=offset;var bytes=new byte[(int)Math.Max(0,file.Length-offset)];int length=0,count;
   while(length<bytes.Length&&(count=file.Read(bytes,length,bytes.Length-length))>0)length+=count;
   string text=(unicode?System.Text.Encoding.Unicode:System.Text.Encoding.UTF8).GetString(bytes,0,length);
   if(offset>(unicode?2:0)){int newline=text.IndexOf('\n');if(newline>=0)text=text.Substring(newline+1);}
   return Phase(text);
  }
 }catch(IOException){return null;}catch(UnauthorizedAccessException){return null;}}
}

