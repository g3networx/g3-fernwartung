// Minimal Office dual interfaces in COM vtable order. No Office installation required on build agents.
using System;
using System.Runtime.InteropServices;
namespace Extensibility {
    public enum ext_ConnectMode : int {}
    public enum ext_DisconnectMode : int {}
    [ComImport, Guid("B65AD801-ABAF-11D0-BB8B-00A0C90F2744"), InterfaceType(ComInterfaceType.InterfaceIsDual)]
    public interface IDTExtensibility2 {
        [DispId(1)] void OnConnection([MarshalAs(UnmanagedType.IDispatch)]object app, ext_ConnectMode mode,
            [MarshalAs(UnmanagedType.IDispatch)]object addin, [MarshalAs(UnmanagedType.SafeArray)]ref Array custom);
        [DispId(2)] void OnDisconnection(ext_DisconnectMode mode,[MarshalAs(UnmanagedType.SafeArray)]ref Array custom);
        [DispId(3)] void OnAddInsUpdate([MarshalAs(UnmanagedType.SafeArray)]ref Array custom);
        [DispId(4)] void OnStartupComplete([MarshalAs(UnmanagedType.SafeArray)]ref Array custom);
        [DispId(5)] void OnBeginShutdown([MarshalAs(UnmanagedType.SafeArray)]ref Array custom);
    }
}
namespace Microsoft.Office.Core {
    [ComImport, Guid("000C0396-0000-0000-C000-000000000046"), InterfaceType(ComInterfaceType.InterfaceIsDual)]
    public interface IRibbonExtensibility {
        [DispId(1)] string GetCustomUI(string ribbonID);
    }
    [ComImport, Guid("000C0395-0000-0000-C000-000000000046"), InterfaceType(ComInterfaceType.InterfaceIsDual)]
    public interface IRibbonControl {
        [DispId(1)] string Id {get;}
        [DispId(2)] object Context { [return:MarshalAs(UnmanagedType.IDispatch)] get; }
        [DispId(3)] string Tag {get;}
    }
}
