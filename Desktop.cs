using System;
using System.Drawing;
using System.Diagnostics;
using System.IO;
using System.Threading.Tasks;
using System.Windows.Forms;
using System.Runtime.InteropServices;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;

internal sealed class Desktop : Form {
    [DllImport("user32.dll")] static extern bool SetProcessDPIAware();
    [DllImport("user32.dll")] static extern bool AllowSetForegroundWindow(int pid);
    [DllImport("user32.dll")] static extern bool SetForegroundWindow(IntPtr hwnd);
    [DllImport("user32.dll")] static extern bool IsIconic(IntPtr hwnd);
    [DllImport("user32.dll")] static extern bool ShowWindow(IntPtr hwnd,int cmd);
    readonly WebView2 view = new WebView2();
    readonly Uri home;

    [STAThread]
    static void Main(){
        SetProcessDPIAware();
        Application.EnableVisualStyles();
        Application.SetCompatibleTextRenderingDefault(false);
        Uri entry;
        if (!Uri.TryCreate(Console.ReadLine(), UriKind.Absolute, out entry) ||
            entry.Scheme!="http" || entry.Host!="127.0.0.1" || entry.AbsolutePath!="/" ||
            entry.UserInfo!="" || entry.Fragment.Length<10) return;
        Application.Run(new Desktop(entry));
    }
    Desktop(Uri entry) {
        home=entry;
        Text="BridgeChat · 双人讨论";
        Icon=Icon.ExtractAssociatedIcon(Application.ExecutablePath);
        StartPosition=FormStartPosition.CenterScreen;
        var bounds=Screen.PrimaryScreen.WorkingArea;
        Size=new Size(Math.Min(1380,bounds.Width),Math.Min(900,bounds.Height));
        MinimumSize=new Size(700,520);
        BackColor=Color.FromArgb(248,248,244);
        view.Dock=DockStyle.Fill;
        Controls.Add(view);
        Shown+=Open;
    }
    async void Open(object sender,EventArgs args){
        try {
            string profile=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                                        "BridgeChatWin","DesktopProfile");
            var engine=await CoreWebView2Environment.CreateAsync(null,profile);
            await view.EnsureCoreWebView2Async(engine);
            var web=view.CoreWebView2;
            web.Settings.AreDevToolsEnabled=false;
            web.Settings.AreDefaultContextMenusEnabled=false;
            web.Settings.IsStatusBarEnabled=false;
            web.Settings.IsWebMessageEnabled=false;
            web.Settings.AreHostObjectsAllowed=false;
            web.Settings.IsPasswordAutosaveEnabled=false;
            web.Settings.IsGeneralAutofillEnabled=false;
            web.NavigationStarting+=(s,e)=>{
                Uri dest;
                e.Cancel=!Uri.TryCreate(e.Uri,UriKind.Absolute,out dest) || dest.Scheme!=home.Scheme ||
                        dest.Authority!=home.Authority || dest.AbsolutePath!="/" || dest.UserInfo!="";
            };
            web.NewWindowRequested+=(s,e)=>{
                e.Handled=true;
                Uri dest;
                if(e.IsUserInitiated && Uri.TryCreate(e.Uri,UriKind.Absolute,out dest) && dest.Scheme=="https"){
                    try { Process.Start(new ProcessStartInfo(dest.AbsoluteUri){UseShellExecute=true}); } catch {}
                }
            };
            web.Navigate(home.AbsoluteUri);
            view.Focus();
        } catch(Exception) {
            if(!IsDisposed) MessageBox.Show("桌面窗口启动失败，请确认已经安装 Microsoft Edge WebView2 运行时。","BridgeChat");
            Close(); return;
        }
        while(!IsDisposed) {
            string message=await Task.Run(()=>Console.ReadLine());
            if(IsDisposed)return;
            if(message==null || message=="exit"){ Close();return; }
            int pid;
            if(message.StartsWith("permit:")&&Int32.TryParse(message.Substring(7),out pid)&&pid>0)
            {
                try {
                    var companion=Process.GetProcessById(pid);
                    if(Path.GetFullPath(companion.MainModule.FileName).Equals(
                            Path.Combine(Application.StartupPath,"BuddyLink.exe"),StringComparison.OrdinalIgnoreCase)){
                        var wins=Array.FindAll(Process.GetProcessesByName("WorkBuddy-app"),
                            p=>p.MainWindowHandle!=IntPtr.Zero&&p.MainWindowTitle=="WorkBuddy");
                        if(wins.Length==1){
                            var h=wins[0].MainWindowHandle;
                            if(IsIconic(h))ShowWindow(h,9);
                            SetForegroundWindow(h);
                        }
                        AllowSetForegroundWindow(pid);
                    }
                } catch(Exception) { }
            }
            if(message=="show"){
                if(WindowState==FormWindowState.Minimized)WindowState=FormWindowState.Normal;
                Show();Activate();BringToFront();
            }
        }
    }
}
