using System;
using System.Diagnostics;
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

    [STAThread]
    private static int Main(string[] args)
    {
        int pid;
        if (args.Length != 8 || !int.TryParse(args[0], out pid) || pid <= 0)
            return 2;
        string app = args[1], appArgs = args[2], log = args[3];
        string setup = args[4], setupArgs = args[5], setupLog = args[6];
        bool closed = false;
        try
        {
            WaitForPrevious(pid);
            closed = true;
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
            if (closed && setup.Length != 0 && File.Exists(app))
            {
                Environment.SetEnvironmentVariable("EMILY_ATUALIZACAO_CONCLUIDA", null);
                try { using (Start(app, appArgs)) { } }
                catch (Exception reopenError) { Log(log, reopenError.ToString()); }
            }
            return 1;
        }
    }
}
