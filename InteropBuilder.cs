// Build-only. Generate .NET declarations from Windows' public UI Automation type library without registration.
using System;
using System.Reflection;
using System.Runtime.InteropServices;
using System.IO;
class InteropBuilder : ITypeLibImporterNotifySink {
    [DllImport("oleaut32.dll",CharSet=CharSet.Unicode,PreserveSig=false)]
    static extern void LoadTypeLibEx(string file,int kind,[MarshalAs(UnmanagedType.Interface)] out object lib);
    public void ReportEvent(ImporterEventKind kind,int code,string msg){}
    public Assembly ResolveRef(object reference){return null;}
    static void Main(){
        object lib;
        LoadTypeLibEx(Path.Combine(Environment.SystemDirectory,"UIAutomationCore.dll"),2,out lib);
        var a=new TypeLibConverter().ConvertTypeLibToAssembly(lib,"NativeUI.dll",
            TypeLibImporterFlags.ImportAsX64,new InteropBuilder(),null,null,"NativeUI",null);
        a.Save("NativeUI.dll");
    }
}
