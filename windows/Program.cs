using System.Diagnostics;
using System.Drawing.Drawing2D;
using System.Runtime.InteropServices;
using System.Text.Json;
using Microsoft.Win32;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;

namespace Pixora.Windows;

internal static class Program
{
    internal const string AppId = "mengboost.Desktop";
    internal const string AppUrl = "https://pixora-rho-eight.vercel.app";
    internal static PixoraWindow? Window;
    internal static bool StartHidden;

    [STAThread]
    private static void Main(string[] args)
    {
        ApplicationConfiguration.Initialize();
        SetCurrentProcessExplicitAppUserModelID(AppId);
        EnsureStartMenuShortcut();

        using var mutex = new Mutex(true, "Local\\mengboost.Desktop.SingleInstance", out var created);
        if (!created) return;

        StartHidden = args.Any(a => a.Equals("--background", StringComparison.OrdinalIgnoreCase));
        if (!StartHidden)
        {
            using var splash = new SplashWindow();
            splash.Show();
            Application.DoEvents();
            Thread.Sleep(1150);
            Window = new PixoraWindow();
            splash.Close();
        }
        else Window = new PixoraWindow();
        Application.Run(Window);
    }

    private static void EnsureStartMenuShortcut()
    {
        try
        {
            var folder = Environment.GetFolderPath(Environment.SpecialFolder.StartMenu);
            var linkPath = Path.Combine(folder, "Programs", "mengboost.lnk");
            if (File.Exists(linkPath)) return;
            Directory.CreateDirectory(Path.GetDirectoryName(linkPath)!);
            var shell = Type.GetTypeFromProgID("WScript.Shell");
            if (shell is null) return;
            dynamic wsh = Activator.CreateInstance(shell)!;
            dynamic shortcut = wsh.CreateShortcut(linkPath);
            shortcut.TargetPath = Application.ExecutablePath;
            shortcut.WorkingDirectory = AppContext.BaseDirectory;
            shortcut.Description = "Открыть mengboost";
            shortcut.IconLocation = Application.ExecutablePath + ",0";
            shortcut.Save();
        }
        catch { }
    }

    [DllImport("shell32.dll", SetLastError = true)]
    private static extern int SetCurrentProcessExplicitAppUserModelID([MarshalAs(UnmanagedType.LPWStr)] string appID);
}

internal sealed class SplashWindow : Form
{
    private readonly System.Windows.Forms.Timer timer = new() { Interval = 30 };
    private float progress;
    public SplashWindow()
    {
        FormBorderStyle = FormBorderStyle.None;
        StartPosition = FormStartPosition.CenterScreen;
        ClientSize = new Size(520, 310);
        BackColor = Color.FromArgb(14, 18, 38);
        ShowInTaskbar = false;
        DoubleBuffered = true;
        timer.Tick += (_, _) => { progress = Math.Min(1f, progress + .025f); Invalidate(); if (progress >= 1) timer.Stop(); };
        timer.Start();
    }
    protected override void OnPaint(PaintEventArgs e)
    {
        base.OnPaint(e);
        var g = e.Graphics;
        g.SmoothingMode = SmoothingMode.AntiAlias;
        using var bg = new LinearGradientBrush(ClientRectangle, Color.FromArgb(13, 18, 42), Color.FromArgb(30, 39, 79), 35f);
        g.FillRectangle(bg, ClientRectangle);
        using var glow = new SolidBrush(Color.FromArgb(35, 112, 103, 255));
        g.FillEllipse(glow, 310, -100, 290, 290);
        using var tile = new LinearGradientBrush(new Rectangle(215, 52, 90, 90), Color.FromArgb(122, 105, 255), Color.FromArgb(35, 190, 220), 45f);
        using var path = Rounded(215, 52, 90, 90, 25);
        g.FillPath(tile, path);
        using var fontLogo = new Font("Segoe UI", 47, FontStyle.Bold, GraphicsUnit.Pixel);
        using var white = new SolidBrush(Color.White);
        g.DrawString("m", fontLogo, white, 226, 54);
        using var titleFont = new Font("Segoe UI", 27, FontStyle.Bold);
        using var titleBrush = new SolidBrush(Color.White);
        var title = "mengboost";
        var size = g.MeasureString(title, titleFont);
        g.DrawString(title, titleFont, titleBrush, (ClientSize.Width - size.Width) / 2, 164);
        using var subFont = new Font("Segoe UI", 9, FontStyle.Regular);
        using var subBrush = new SolidBrush(Color.FromArgb(165, 190, 207, 239));
        var subtitle = "YOUR SPACE. YOUR PEOPLE.";
        var subSize = g.MeasureString(subtitle, subFont);
        g.DrawString(subtitle, subFont, subBrush, (ClientSize.Width - subSize.Width) / 2, 207);
        using var track = new SolidBrush(Color.FromArgb(50, 255, 255, 255));
        using var trackPath = Rounded(175, 258, 170, 4, 2);
        g.FillPath(track, trackPath);
        using var fill = new LinearGradientBrush(new Rectangle(175, 258, Math.Max(1, (int)(170 * progress)), 4), Color.FromArgb(122, 105, 255), Color.FromArgb(35, 190, 220), 0f);
        using var fillPath = Rounded(175, 258, Math.Max(1, (int)(170 * progress)), 4, 2);
        g.FillPath(fill, fillPath);
    }
    private static GraphicsPath Rounded(int x, int y, int w, int h, int r)
    {
        var p = new GraphicsPath();
        p.AddArc(x, y, r, r, 180, 90); p.AddArc(x+w-r, y, r, r, 270, 90);
        p.AddArc(x+w-r, y+h-r, r, r, 0, 90); p.AddArc(x, y+h-r, r, r, 90, 90);
        p.CloseFigure(); return p;
    }
}

internal sealed class PixoraWindow : Form
{
    private readonly WebView2 browser = new() { Dock = DockStyle.Fill };
    private readonly NotifyIcon tray = new();
    private readonly ToolStripMenuItem startupItem = new("Запускать вместе с Windows");
    private readonly string dataFolder = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "mengboost");
    private readonly HttpClient http = new();
    private bool exiting;
    private bool browserReady;
    private long lastMessageId;

    public PixoraWindow()
    {
        Text = "mengboost";
        Width = 1320; Height = 860;
        MinimumSize = new Size(900, 620);
        StartPosition = FormStartPosition.CenterScreen;
        BackColor = Color.FromArgb(14, 18, 38);
        Icon = CreateAppIcon();
        Controls.Add(browser);
        BuildTray();
        startupItem.Checked = IsStartupEnabled();
        startupItem.Click += (_, _) => SetStartup(!IsStartupEnabled());
        FormClosing += (_, e) =>
        {
            if (!exiting)
            {
                e.Cancel = true;
                Hide();
                tray.ShowBalloonTip(1200, "mengboost", "Приложение продолжает работать в фоновом режиме.", ToolTipIcon.Info);
            }
        };
        Resize += (_, _) => { if (WindowState == FormWindowState.Minimized) Hide(); };
        Shown += async (_, _) => { if (Program.StartHidden) Hide(); await InitializeBrowser(); };
    }

    private void BuildTray()
    {
        var menu = new ContextMenuStrip();
        menu.Items.Add("Открыть mengboost", null, (_, _) => RestoreWindow());
        menu.Items.Add(startupItem);
        menu.Items.Add(new ToolStripSeparator());
        menu.Items.Add("Выйти", null, (_, _) => ExitApplication());
        tray.Icon = Icon;
        tray.Text = "mengboost";
        tray.ContextMenuStrip = menu;
        tray.Visible = true;
        tray.DoubleClick += (_, _) => RestoreWindow();
    }

    private async Task InitializeBrowser()
    {
        try
        {
            Directory.CreateDirectory(dataFolder);
            var profile = Path.Combine(dataFolder, "WebView2");
            var environment = await CoreWebView2Environment.CreateAsync(null, profile);
            await browser.EnsureCoreWebView2Async(environment);
            var core = browser.CoreWebView2;
            core.Settings.IsStatusBarEnabled = false;
            core.Settings.AreDevToolsEnabled = false;
            core.Settings.AreDefaultContextMenusEnabled = true;
            core.Settings.IsZoomControlEnabled = true;
            core.PermissionRequested += (_, args) =>
            {
                var trusted = Uri.TryCreate(args.Uri, UriKind.Absolute, out var uri) &&
                    uri.Host.Equals("pixora-rho-eight.vercel.app", StringComparison.OrdinalIgnoreCase);
                if (trusted && (args.PermissionKind == CoreWebView2PermissionKind.Microphone ||
                                args.PermissionKind == CoreWebView2PermissionKind.Camera))
                    args.State = CoreWebView2PermissionState.Allow;
                else args.State = CoreWebView2PermissionState.Deny;
            };
            core.WebMessageReceived += OnWebMessage;
            core.NewWindowRequested += (_, args) =>
            {
                args.Handled = true;
                if (Uri.TryCreate(args.Uri, UriKind.Absolute, out var uri) && uri.Host == "pixora-rho-eight.vercel.app")
                    core.Navigate(uri.ToString());
                else if (Uri.TryCreate(args.Uri, UriKind.Absolute, out uri))
                    Process.Start(new ProcessStartInfo(uri.ToString()) { UseShellExecute = true });
            };
            core.NavigationStarting += (_, args) =>
            {
                if (Uri.TryCreate(args.Uri, UriKind.Absolute, out var uri) && uri.Host != "pixora-rho-eight.vercel.app")
                {
                    args.Cancel = true;
                    Process.Start(new ProcessStartInfo(uri.ToString()) { UseShellExecute = true });
                }
            };
            await core.AddScriptToExecuteOnDocumentCreatedAsync(DesktopNotificationBridge);
            core.Navigate(Program.AppUrl);
            browserReady = true;
        }
        catch (Exception ex)
        {
            MessageBox.Show(this, ex.Message + Environment.NewLine + Environment.NewLine +
                "Установите Microsoft Edge WebView2 Runtime и повторите запуск.",
                "mengboost — ошибка запуска", MessageBoxButtons.OK, MessageBoxIcon.Error);
        }
    }

    private const string DesktopNotificationBridge = """
    (() => {
      if (window.__mengboostDesktopBridge) return;
      window.__mengboostDesktopBridge = true;
      const poll = async () => {
        try {
          const key = 'mengboost.desktop.lastMessageId';
          let since = localStorage.getItem(key);
          if (since === null) {
            const base = await fetch('/api/desktop_notifications?baseline=1', {credentials:'same-origin'});
            if (!base.ok) return;
            const data = await base.json();
            localStorage.setItem(key, String(data.last_id || 0));
            return;
          }
          const response = await fetch('/api/desktop_notifications?since_id=' + encodeURIComponent(since), {credentials:'same-origin', cache:'no-store'});
          if (!response.ok) return;
          const data = await response.json();
          for (const item of (data.notifications || [])) {
            window.chrome.webview.postMessage({type:'message', item});
            since = String(Math.max(Number(since || 0), Number(item.id || 0)));
          }
          localStorage.setItem(key, since);
        } catch (_) {}
      };
      setTimeout(poll, 2500);
      setInterval(poll, 9000);
    })();
    """;

    private async void OnWebMessage(object? sender, CoreWebView2WebMessageReceivedEventArgs e)
    {
        try
        {
            using var doc = JsonDocument.Parse(e.WebMessageAsJson);
            if (doc.RootElement.GetProperty("type").GetString() != "message") return;
            var item = doc.RootElement.GetProperty("item");
            var id = item.GetProperty("id").GetInt64();
            if (id <= lastMessageId) return;
            lastMessageId = id;
            var senderId = item.GetProperty("sender_id").GetInt64().ToString();
            var name = item.GetProperty("name").GetString() ?? "Новое сообщение";
            var text = item.GetProperty("content").GetString() ?? "";
            var fileType = item.GetProperty("file_type").GetString() ?? "text";
            if (string.IsNullOrWhiteSpace(text))
                text = fileType switch { "image" => "Отправил(а) фотографию", "audio" => "Отправил(а) голосовое сообщение", "video" => "Отправил(а) видео", _ => "Отправил(а) файл" };
            var avatar = item.GetProperty("avatar_url").GetString() ?? "";
            await ShowMessageToast(senderId, name, text, avatar);
        }
        catch { }
    }

    private async Task ShowMessageToast(string senderId, string senderName, string message, string avatarUrl)
    {
        Image? avatar = null;
        if (Uri.TryCreate(avatarUrl, UriKind.Absolute, out var avatarUri) && avatarUri.Scheme == Uri.UriSchemeHttps)
        {
            try
            {
                var bytes = await http.GetByteArrayAsync(avatarUri);
                using var stream = new MemoryStream(bytes);
                using var source = Image.FromStream(stream);
                avatar = new Bitmap(source);
            }
            catch { }
        }
        var popup = new DesktopToastWindow(senderName, message, avatar, () => OpenChat(senderId, senderName));
        popup.Show();
    }


    public void OpenChat(string recipientId, string senderName)
    {
        if (IsDisposed) return;
        RestoreWindow();
        if (!browserReady || browser.CoreWebView2 is null) return;
        browser.CoreWebView2.Navigate(Program.AppUrl + "/?to=" + Uri.EscapeDataString(recipientId));
        browser.CoreWebView2.NavigationCompleted += FocusComposerOnce;
    }

    private void FocusComposerOnce(object? sender, CoreWebView2NavigationCompletedEventArgs e)
    {
        browser.CoreWebView2.NavigationCompleted -= FocusComposerOnce;
        browser.CoreWebView2.ExecuteScriptAsync("document.querySelector('#messageInput')?.focus();");
    }

    private void RestoreWindow()
    {
        Show();
        WindowState = FormWindowState.Normal;
        Activate();
        tray.Visible = true;
    }

    private void ExitApplication()
    {
        exiting = true;
        tray.Visible = false;
        http.Dispose();
        Close();
        Application.Exit();
    }

    private bool IsStartupEnabled()
    {
        using var key = Registry.CurrentUser.OpenSubKey(@"Software\Microsoft\Windows\CurrentVersion\Run", false);
        return key?.GetValue("mengboost") is string;
    }

    private void SetStartup(bool enabled)
    {
        using var key = Registry.CurrentUser.OpenSubKey(@"Software\Microsoft\Windows\CurrentVersion\Run", true);
        if (key is null) return;
        if (enabled) key.SetValue("mengboost", "\"" + Application.ExecutablePath + "\" --background");
        else key.DeleteValue("mengboost", false);
        startupItem.Checked = enabled;
    }

    private static Icon CreateAppIcon()
    {
        using var bitmap = new Bitmap(64, 64);
        using (var g = Graphics.FromImage(bitmap))
        {
            g.SmoothingMode = SmoothingMode.AntiAlias;
            using var bg = new LinearGradientBrush(new Rectangle(0,0,64,64), Color.FromArgb(122,105,255), Color.FromArgb(35,190,220), 45f);
            using var path = new GraphicsPath();
            path.AddArc(1,1,22,22,180,90); path.AddArc(41,1,22,22,270,90);
            path.AddArc(41,41,22,22,0,90); path.AddArc(1,41,22,22,90,90); path.CloseFigure();
            g.FillPath(bg,path);
            using var font = new Font("Segoe UI", 39, FontStyle.Bold, GraphicsUnit.Pixel);
            using var brush = new SolidBrush(Color.White);
            g.DrawString("m",font,brush,8,4);
        }
        return Icon.FromHandle(bitmap.GetHicon());
    }

    protected override void OnFormClosed(FormClosedEventArgs e)
    {
        tray.Visible = false;
        tray.Dispose();
        base.OnFormClosed(e);
    }
}


internal sealed class DesktopToastWindow : Form
{
    private readonly System.Windows.Forms.Timer lifetime = new() { Interval = 7800 };
    private readonly Image? avatar;
    private readonly Action reply;
    private bool closing;

    public DesktopToastWindow(string sender, string message, Image? avatarImage, Action onReply)
    {
        avatar = avatarImage;
        reply = onReply;
        FormBorderStyle = FormBorderStyle.None;
        ShowInTaskbar = false;
        TopMost = true;
        StartPosition = FormStartPosition.Manual;
        ClientSize = new Size(390, 132);
        BackColor = Color.FromArgb(23, 29, 51);
        DoubleBuffered = true;

        var avatarBox = new PictureBox
        {
            Location = new Point(17, 25),
            Size = new Size(54, 54),
            SizeMode = PictureBoxSizeMode.Zoom,
            BackColor = Color.FromArgb(65, 74, 116),
            Image = avatar ?? MakeFallbackAvatar()
        };
        using (var circle = new GraphicsPath())
        {
            circle.AddEllipse(0, 0, 54, 54);
            avatarBox.Region = new Region(circle);
        }

        var name = new Label
        {
            Text = sender,
            Location = new Point(84, 17),
            Size = new Size(265, 23),
            ForeColor = Color.White,
            Font = new Font("Segoe UI", 10, FontStyle.Bold),
            AutoEllipsis = true
        };
        var preview = new Label
        {
            Text = message.Length > 100 ? message[..100] + "…" : message,
            Location = new Point(84, 43),
            Size = new Size(285, 34),
            ForeColor = Color.FromArgb(190, 201, 224),
            Font = new Font("Segoe UI", 9, FontStyle.Regular),
            AutoEllipsis = true
        };
        var answer = new Button
        {
            Text = "Ответить",
            Location = new Point(265, 86),
            Size = new Size(105, 31),
            FlatStyle = FlatStyle.Flat,
            BackColor = Color.FromArgb(105, 98, 245),
            ForeColor = Color.White,
            Font = new Font("Segoe UI", 9, FontStyle.Bold),
            Cursor = Cursors.Hand
        };
        answer.FlatAppearance.BorderSize = 0;
        answer.Click += (_, _) => ActivateReply();

        var close = new Label
        {
            Text = "×",
            Location = new Point(360, 5),
            Size = new Size(22, 22),
            ForeColor = Color.FromArgb(145, 157, 190),
            Font = new Font("Segoe UI", 15, FontStyle.Regular),
            TextAlign = ContentAlignment.MiddleCenter,
            Cursor = Cursors.Hand
        };
        close.Click += (_, _) => ClosePopup();

        Controls.Add(avatarBox);
        Controls.Add(name);
        Controls.Add(preview);
        Controls.Add(answer);
        Controls.Add(close);
        foreach (Control control in Controls)
            if (control != answer && control != close) control.Click += (_, _) => ActivateReply();

        lifetime.Tick += (_, _) => ClosePopup();
        Shown += (_, _) =>
        {
            var area = Screen.FromPoint(Cursor.Position).WorkingArea;
            Location = new Point(area.Right - Width - 18, area.Bottom - Height - 18);
            lifetime.Start();
        };
        FormClosed += (_, _) =>
        {
            lifetime.Dispose();
            if (avatar is not null) avatar.Dispose();
        };
    }

    private void ActivateReply()
    {
        if (closing) return;
        closing = true;
        lifetime.Stop();
        reply();
        Close();
    }

    private void ClosePopup()
    {
        if (closing) return;
        closing = true;
        lifetime.Stop();
        Close();
    }

    protected override void OnPaint(PaintEventArgs e)
    {
        base.OnPaint(e);
        e.Graphics.SmoothingMode = SmoothingMode.AntiAlias;
        using var path = new GraphicsPath();
        var r = 18;
        path.AddArc(0, 0, r, r, 180, 90);
        path.AddArc(Width-r-1, 0, r, r, 270, 90);
        path.AddArc(Width-r-1, Height-r-1, r, r, 0, 90);
        path.AddArc(0, Height-r-1, r, r, 90, 90);
        path.CloseFigure();
        Region = new Region(path);
        using var pen = new Pen(Color.FromArgb(65, 83, 130), 1);
        e.Graphics.DrawPath(pen, path);
    }

    private static Image MakeFallbackAvatar()
    {
        var bitmap = new Bitmap(54, 54);
        using var g = Graphics.FromImage(bitmap);
        g.SmoothingMode = SmoothingMode.AntiAlias;
        using var brush = new LinearGradientBrush(new Rectangle(0, 0, 54, 54),
            Color.FromArgb(122, 105, 255), Color.FromArgb(35, 190, 220), 45f);
        g.FillEllipse(brush, 0, 0, 54, 54);
        using var font = new Font("Segoe UI", 23, FontStyle.Bold);
        using var white = new SolidBrush(Color.White);
        g.DrawString("m", font, white, 12, 8);
        return bitmap;
    }
}
