using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;

namespace Pixora.Windows;

internal static class Program
{
    [STAThread]
    private static void Main()
    {
        ApplicationConfiguration.Initialize();
        Application.Run(new PixoraWindow());
    }
}

internal sealed class PixoraWindow : Form
{
    private readonly WebView2 browser = new() { Dock = DockStyle.Fill };

    public PixoraWindow()
    {
        Text = "mengboost";
        Width = 1280;
        Height = 820;
        MinimumSize = new Size(820, 560);
        StartPosition = FormStartPosition.CenterScreen;
        BackColor = Color.FromArgb(14, 18, 38);
        Controls.Add(browser);
        Shown += async (_, _) => await InitializeBrowser();
    }

    private async Task InitializeBrowser()
    {
        try
        {
            await browser.EnsureCoreWebView2Async();
            var core = browser.CoreWebView2;
            core.Settings.IsStatusBarEnabled = false;
            core.Settings.AreDevToolsEnabled = false;
            core.Settings.AreDefaultContextMenusEnabled = true;
            core.Settings.IsZoomControlEnabled = false;
            core.PermissionRequested += (_, args) =>
            {
                var trusted = args.Uri.StartsWith(
                    "https://pixora-rho-eight.vercel.app",
                    StringComparison.OrdinalIgnoreCase
                );
                if (trusted && (args.PermissionKind == CoreWebView2PermissionKind.Microphone ||
                                args.PermissionKind == CoreWebView2PermissionKind.Camera))
                    args.State = CoreWebView2PermissionState.Allow;
                else
                    args.State = CoreWebView2PermissionState.Deny;
            };
            core.NewWindowRequested += (_, args) =>
            {
                args.Handled = true;
                if (Uri.TryCreate(args.Uri, UriKind.Absolute, out var uri) &&
                    uri.Host == "pixora-rho-eight.vercel.app")
                    core.Navigate(uri.ToString());
                else if (Uri.TryCreate(args.Uri, UriKind.Absolute, out uri))
                    System.Diagnostics.Process.Start(new System.Diagnostics.ProcessStartInfo(uri.ToString()) { UseShellExecute = true });
            };
            core.NavigationStarting += (_, args) =>
            {
                if (Uri.TryCreate(args.Uri, UriKind.Absolute, out var uri) &&
                    uri.Host != "pixora-rho-eight.vercel.app")
                {
                    args.Cancel = true;
                    System.Diagnostics.Process.Start(new System.Diagnostics.ProcessStartInfo(uri.ToString()) { UseShellExecute = true });
                }
            };
            core.Navigate("https://pixora-rho-eight.vercel.app");
        }
        catch (Exception ex)
        {
            MessageBox.Show(this, ex.Message, "mengboost — startup error", MessageBoxButtons.OK, MessageBoxIcon.Error);
        }
    }
}
