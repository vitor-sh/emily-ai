using System;
using System.Diagnostics;
using System.Collections.Generic;
using System.Threading;
using System.IO;
using System.Windows.Forms;

internal static class EmilyUpdateHelper
{
    private static Process Start(string file, string arguments)
    {
        return Process.Start(new ProcessStartInfo(file, arguments) {
            UseShellExecute = false,
            WorkingDirectory = Path.GetDirectoryName(file)
        });
    }

    private static void Log(string path, string text)
    {
        try { File.AppendAllText(path, DateTimeOffset.Now.ToString("O") + " " + text + Environment.NewLine); }
        catch (IOException) { }
        catch (UnauthorizedAccessException) { }
    }

    private static void WaitForPrevious(int pid)
    {
        Process previous;
        try { previous = Process.GetProcessById(pid); }
        catch (ArgumentException) { return; }
        using (previous)
        {
            if (!previous.WaitForExit(60000))
                throw new InvalidOperationException("A Emily não terminou de fechar em 60 segundos.");
        }
    }

    private static void Move(string source, string target)
    {
        for (int attempt = 0; ; attempt++)
        {
            try { File.Move(source, target); return; }
            catch (IOException) { if (attempt == 20) throw; Thread.Sleep(250); }
        }
    }

    private static void ApplyPatch(string app, string appArgs, string patch, string log)
    {
        string root = Path.GetDirectoryName(app);
        var saved = new List<string>();
        var installed = new List<string>();
        bool cleanup = true;
        try
        {
            foreach (string name in File.ReadLines(Path.Combine(patch, "arquivos.txt")))
            {
                string relative = name.Replace('/', Path.DirectorySeparatorChar);
                string target = Path.GetFullPath(Path.Combine(root, relative));
                if (target != app && !target.StartsWith(Path.Combine(root, "_internal") + Path.DirectorySeparatorChar,
                                                       StringComparison.OrdinalIgnoreCase))
                    throw new InvalidDataException("Caminho inválido na atualização da Emily.");
                string backup = Path.Combine(patch, "anteriores", relative);
                Directory.CreateDirectory(Path.GetDirectoryName(target));
                if (File.Exists(target))
                {
                    Directory.CreateDirectory(Path.GetDirectoryName(backup));
                    Move(target, backup);
                    saved.Add(relative);
                }
                Move(Path.Combine(patch, "novos", relative), target);
                installed.Add(relative);
            }
            Environment.SetEnvironmentVariable("EMILY_ATUALIZACAO_CONCLUIDA", "1");
            using (Process process = Start(app, appArgs))
                Log(log, "Atualização aplicada. PID " + process.Id);
        }
        catch
        {
            cleanup = false;
            foreach (string relative in installed)
                File.Delete(Path.Combine(root, relative));
            foreach (string relative in saved)
                Move(Path.Combine(patch, "anteriores", relative), Path.Combine(root, relative));
            cleanup = true;
            throw;
        }
        finally
        {
            if (cleanup)
            {
                try { Directory.Delete(patch, true); }
                catch (IOException error) { Log(log, error.Message); }
                catch (UnauthorizedAccessException error) { Log(log, error.Message); }
            }
        }
    }

    [STAThread]
    private static int Main(string[] args)
    {
        int pid;
        if ((args.Length != 8 && args.Length != 9) || !int.TryParse(args[0], out pid) || pid <= 0)
            return 2;
        string app = args[1], appArgs = args[2], log = args[3];
        string setup = args[4], setupArgs = args[5], setupLog = args[6];
        string patch = args.Length == 9 ? args[8] : "";
        bool closed = false;
        try
        {
            WaitForPrevious(pid);
            closed = true;
            if (patch.Length != 0)
            {
                ApplyPatch(app, appArgs, patch, log);
                return 0;
            }
            if (setup.Length != 0)
            {
                using (Process installation = Start(setup, setupArgs))
                {
                    installation.WaitForExit();
                    if (installation.ExitCode != 0)
                        throw new InvalidOperationException("A instalação da Emily falhou (código " + installation.ExitCode + "). Log do instalador: " + setupLog);
                }
                Environment.SetEnvironmentVariable("EMILY_ATUALIZACAO_CONCLUIDA", "1");
            }
            using (Process appProcess = Start(app, appArgs))
                Log(log, "Processo da Emily iniciado. PID " + appProcess.Id);
            return 0;
        }
        catch (Exception error)
        {
            Log(log, error.ToString());
            if (args[7] == "1")
                MessageBox.Show(error.Message + "\n\nLog: " + log, "Emily",
                                MessageBoxButtons.OK, MessageBoxIcon.Error);
            if (closed && (setup.Length != 0 || patch.Length != 0 && !Directory.Exists(patch)) && File.Exists(app))
            {
                Environment.SetEnvironmentVariable("EMILY_ATUALIZACAO_CONCLUIDA", null);
                try { using (Start(app, appArgs)) { } }
                catch (Exception reopenError) { Log(log, reopenError.ToString()); }
            }
            return 1;
        }
    }
}
