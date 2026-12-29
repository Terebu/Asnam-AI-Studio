using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Windows.Forms;

internal static class Program
{
    [STAThread]
    private static void Main()
    {
        Application.EnableVisualStyles();
        Application.SetCompatibleTextRenderingDefault(false);
        Application.Run(new SetupForm());
    }
}

internal sealed class SetupForm : Form
{
    private readonly TextBox installDir = new TextBox();
    private readonly TextBox modelsDir = new TextBox();
    private readonly Label status = new Label();

    public SetupForm()
    {
        Text = "ASNAM AI Studio Setup";
        Width = 640;
        Height = 320;
        FormBorderStyle = FormBorderStyle.FixedDialog;
        MaximizeBox = false;
        StartPosition = FormStartPosition.CenterScreen;

        var intro = new Label
        {
            Left = 20,
            Top = 16,
            Width = 580,
            Height = 48,
            Text = "Install ASNAM AI Studio on this computer. Existing conversations, models, and settings in the chosen folders are kept.",
        };
        Controls.Add(intro);

        Controls.Add(MakeLabel("Installation folder", 72));
        installDir.SetBounds(20, 96, 470, 28);
        installDir.Text = Directory.Exists(@"D:\") ? @"D:\ASNAM-AI-Studio" : Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "ASNAM-AI-Studio");
        Controls.Add(installDir);
        Controls.Add(MakeBrowse(500, 94, installDir));

        Controls.Add(MakeLabel("Model storage folder", 136));
        modelsDir.SetBounds(20, 160, 470, 28);
        modelsDir.Text = Path.Combine(installDir.Text, "models");
        Controls.Add(modelsDir);
        Controls.Add(MakeBrowse(500, 158, modelsDir));

        var install = new Button { Text = "Install", Left = 20, Top = 210, Width = 120, Height = 32 };
        install.Click += (_, __) => Install();
        Controls.Add(install);

        status.SetBounds(160, 216, 440, 28);
        Controls.Add(status);
    }

    private static Label MakeLabel(string text, int top)
    {
        return new Label { Left = 20, Top = top, Width = 400, Height = 20, Text = text };
    }

    private Button MakeBrowse(int left, int top, TextBox target)
    {
        var button = new Button { Text = "Browse", Left = left, Top = top, Width = 100, Height = 28 };
        button.Click += (_, __) =>
        {
            using (var dialog = new FolderBrowserDialog())
            {
                dialog.SelectedPath = target.Text;
                if (dialog.ShowDialog(this) == DialogResult.OK)
                {
                    target.Text = dialog.SelectedPath;
                }
            }
        };
        return button;
    }

    private void Install()
    {
        try
        {
            var installRoot = installDir.Text.Trim();
            var modelRoot = modelsDir.Text.Trim();
            if (installRoot.Length == 0 || modelRoot.Length == 0)
            {
                throw new InvalidOperationException("Choose both folders before installing.");
            }
            if (installRoot.StartsWith(@"C:\Windows", StringComparison.OrdinalIgnoreCase))
            {
                throw new InvalidOperationException("Choose a normal application folder, not a Windows system folder.");
            }

            Directory.CreateDirectory(installRoot);
            foreach (var name in new[] { "runtime", "engines", "models", "projects", "plugins", "assets", "cache", "config", "logs" })
            {
                Directory.CreateDirectory(Path.Combine(installRoot, name));
            }
            Directory.CreateDirectory(modelRoot);

            var payloadRoot = FindPayloadRoot();
            var sourceRoot = FindSourceRoot(false);
            var builtExe = FindBuiltExe(payloadRoot, sourceRoot);
            var rootExe = Path.Combine(installRoot, "ASNAM AI Studio.exe");
            if (!PathsEqual(builtExe, rootExe))
            {
                File.Copy(builtExe, rootExe, true);
            }

            var runtimeBackend = Path.Combine(installRoot, "runtime", "backend");
            var payloadBackend = Path.Combine(payloadRoot ?? "", "runtime", "backend");
            if (Directory.Exists(payloadBackend) && !PathsEqual(payloadBackend, runtimeBackend))
            {
                CopyDirectory(payloadBackend, runtimeBackend);
            }
            else if (!string.IsNullOrEmpty(sourceRoot))
            {
                CopyDirectory(Path.Combine(sourceRoot, "backend"), runtimeBackend);
            }
            else if (!Directory.Exists(runtimeBackend))
            {
                throw new DirectoryNotFoundException("The studio runtime was not found next to setup or in the existing installation.");
            }
            EnsureRuntimeVenv(installRoot, sourceRoot, payloadRoot);

            File.WriteAllText(
                Path.Combine(installRoot, "asnam-install.json"),
                "{\n" +
                "  \"install_dir\": \"" + Escape(installRoot) + "\",\n" +
                "  \"data_dir\": \"" + Escape(installRoot) + "\",\n" +
                "  \"models_dir\": \"" + Escape(modelRoot) + "\",\n" +
                "  \"runtime_root\": \"" + Escape(installRoot) + "\",\n" +
                "  \"source_root\": \"" + Escape(sourceRoot ?? installRoot) + "\",\n" +
                "  \"version\": \"0.6.1\"\n" +
                "}\n");
            Directory.CreateDirectory(Path.Combine(installRoot, "config"));
            File.WriteAllText(
                Path.Combine(installRoot, "config", "paths.json"),
                "{\n  \"data_dir\": \"" + Escape(installRoot) + "\",\n  \"models_dir\": \"" + Escape(modelRoot) + "\"\n}\n");

            CreateShortcut(Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory), "ASNAM AI Studio.lnk"), rootExe, installRoot);
            var startMenu = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.StartMenu), "Programs");
            Directory.CreateDirectory(startMenu);
            CreateShortcut(Path.Combine(startMenu, "ASNAM AI Studio.lnk"), rootExe, installRoot);

            status.Text = "Installed. You can open ASNAM AI Studio from the desktop shortcut.";
            MessageBox.Show(this, "ASNAM AI Studio is ready. Existing data in the selected folders was kept.", "Setup complete");
        }
        catch (Exception ex)
        {
            status.Text = "Setup could not finish.";
            MessageBox.Show(this, ex.Message, "Setup failed");
        }
    }

    private static string FindPayloadRoot()
    {
        var baseDir = AppDomain.CurrentDomain.BaseDirectory;
        var candidates = new[]
        {
            Path.Combine(baseDir, "payload"),
            Path.GetFullPath(Path.Combine(baseDir, "..", "payload")),
        };
        foreach (var candidate in candidates)
        {
            if (File.Exists(Path.Combine(candidate, "ASNAM AI Studio.exe")) && Directory.Exists(Path.Combine(candidate, "runtime", "backend")))
            {
                return candidate;
            }
        }
        return null;
    }

    private static string FindSourceRoot(bool required)
    {
        var cursor = new DirectoryInfo(AppDomain.CurrentDomain.BaseDirectory);
        for (var i = 0; i < 8 && cursor != null; i++)
        {
            if (File.Exists(Path.Combine(cursor.FullName, "README.md")) && Directory.Exists(Path.Combine(cursor.FullName, "backend")))
            {
                return cursor.FullName;
            }
            cursor = cursor.Parent;
        }
        if (required)
        {
            throw new DirectoryNotFoundException("The ASNAM AI Studio source folder was not found.");
        }
        return null;
    }

    private static string FindBuiltExe(string payloadRoot, string sourceRoot)
    {
        var candidates = new[]
        {
            payloadRoot == null ? null : Path.Combine(payloadRoot, "ASNAM AI Studio.exe"),
            sourceRoot == null ? null : Path.Combine(sourceRoot, "apps", "desktop", "src-tauri", "target", "release", "asnam-ai-studio.exe"),
        };
        foreach (var candidate in candidates)
        {
            if (!string.IsNullOrEmpty(candidate) && File.Exists(candidate))
            {
                return candidate;
            }
        }
        throw new FileNotFoundException("Build the desktop application before running setup.");
    }

    private static void EnsureRuntimeVenv(string installRoot, string sourceRoot, string payloadRoot)
    {
        var venvPython = Path.Combine(installRoot, "runtime", "venv", "Scripts", "python.exe");
        var payloadVenv = payloadRoot == null ? null : Path.Combine(payloadRoot, "runtime", "venv");
        if (!File.Exists(venvPython) && payloadVenv != null && Directory.Exists(payloadVenv) && !PathsEqual(payloadVenv, Path.Combine(installRoot, "runtime", "venv")))
        {
            CopyDirectory(payloadVenv, Path.Combine(installRoot, "runtime", "venv"));
        }
        if (File.Exists(venvPython))
        {
            return;
        }
        if (string.IsNullOrEmpty(sourceRoot))
        {
            throw new FileNotFoundException("The local Python runtime is missing. Reinstall from the full payload.");
        }
        var python = Environment.GetEnvironmentVariable("ASNAM_PYTHON_BASE") ?? "python";
        Run(python, "-m venv \"" + Path.Combine(installRoot, "runtime", "venv") + "\"");
        Run(venvPython, "-m pip install -r \"" + Path.Combine(sourceRoot, "backend", "requirements.txt") + "\"");
    }

    private static bool PathsEqual(string left, string right)
    {
        return string.Equals(Path.GetFullPath(left).TrimEnd('\\'), Path.GetFullPath(right).TrimEnd('\\'), StringComparison.OrdinalIgnoreCase);
    }

    private static void Run(string fileName, string arguments)
    {
        var start = new ProcessStartInfo
        {
            FileName = fileName,
            Arguments = arguments,
            UseShellExecute = false,
            CreateNoWindow = true,
        };
        using (var process = Process.Start(start))
        {
            if (process == null)
            {
                throw new InvalidOperationException("Could not start " + fileName);
            }
            process.WaitForExit();
            if (process.ExitCode != 0)
            {
                throw new InvalidOperationException(fileName + " failed with exit code " + process.ExitCode);
            }
        }
    }

    private static void CopyDirectory(string source, string destination)
    {
        Directory.CreateDirectory(destination);
        foreach (var directory in Directory.GetDirectories(source, "*", SearchOption.AllDirectories))
        {
            Directory.CreateDirectory(directory.Replace(source, destination));
        }
        foreach (var file in Directory.GetFiles(source, "*", SearchOption.AllDirectories))
        {
            if (file.Contains("\\__pycache__\\"))
            {
                continue;
            }
            var target = file.Replace(source, destination);
            Directory.CreateDirectory(Path.GetDirectoryName(target) ?? destination);
            File.Copy(file, target, true);
        }
    }

    private static void CreateShortcut(string shortcutPath, string targetPath, string workingDirectory)
    {
        var shellType = Type.GetTypeFromProgID("WScript.Shell");
        if (shellType == null)
        {
            return;
        }
        dynamic shell = Activator.CreateInstance(shellType);
        var shortcut = shell.CreateShortcut(shortcutPath);
        shortcut.TargetPath = targetPath;
        shortcut.WorkingDirectory = workingDirectory;
        shortcut.Description = "ASNAM AI Studio";
        shortcut.Save();
    }

    private static string Escape(string value)
    {
        return value.Replace("\\", "\\\\");
    }
}
