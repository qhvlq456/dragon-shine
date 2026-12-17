using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Text;
using UnityEditor;
using UnityEditor.TestTools.TestRunner.Api;
using UnityEngine;

/// <summary>
/// 열린 에디터에서 EditMode 시험을 한 번에 돌리고 결과를 파일로 남긴다(crew.py가 `unity command script run`으로 부른다).
/// 이어서 실행(sync)이면 시험 묶음마다 에디터 한 프레임을 기다리지 않는다.
/// </summary>
public static class BatchTests
{
    /// <param name="outPath">결과 파일(끝났을 때만 생긴다).</param>
    /// <param name="groups">이름 정규식 여러 개(줄바꿈으로 나눔). 비면 전체.</param>
    /// <param name="sync">이어서 실행.</param>
    /// <param name="skipPath">뺄 시험 메서드의 전체 이름이 한 줄에 하나씩 든 파일. 비었거나 없으면 빼지 않는다.</param>
    public static string Run(string outPath, string groups, bool sync, string skipPath)
    {
        File.Delete(outPath);
        var names = (groups ?? "").Split(new[] { '\n' }, StringSplitOptions.RemoveEmptyEntries);
        // 시험 틀이 앞의 !를 "빼기"로 읽는다. 정규식으로 묶으면 시험마다 다시 해석해 몇 분이 더 든다.
        var skip = File.Exists(skipPath) ? File.ReadAllLines(skipPath).Where(line => line.Length > 0).Select(line => "!" + line).ToArray() : new string[0];
        var filter = new Filter { testMode = TestMode.EditMode, groupNames = names.Length > 0 ? names : null, testNames = skip.Length > 0 ? skip : null };
        var api = ScriptableObject.CreateInstance<TestRunnerApi>();
        var recorder = new Recorder(api, outPath);
        api.RegisterCallbacks(recorder);
        api.Execute(new ExecutionSettings(filter) { runSynchronously = sync });
        return File.Exists(outPath) ? "끝" : "시작";
    }

    private sealed class Recorder : ICallbacks
    {
        private readonly TestRunnerApi api;
        private readonly string outPath;
        private readonly Stopwatch clock = Stopwatch.StartNew();
        private readonly List<string> rows = new List<string>();
        private readonly List<double> ticks = new List<double>();
        private double startedAt;
        private double lastTick = -1;

        public Recorder(TestRunnerApi api, string outPath)
        {
            this.api = api;
            this.outPath = outPath;
            EditorApplication.update += Tick;
        }

        public void RunStarted(ITestAdaptor testsToRun) { }

        public void TestStarted(ITestAdaptor test) => startedAt = clock.Elapsed.TotalSeconds;

        public void TestFinished(ITestResultAdaptor result)
        {
            if (result.HasChildren || result.Test.IsSuite)
            {
                return;
            }
            var seconds = (clock.Elapsed.TotalSeconds - startedAt).ToString("F3", CultureInfo.InvariantCulture);
            var failed = result.TestStatus == TestStatus.Failed;
            rows.Add(string.Join("\t", result.TestStatus, seconds, Flat(result.Test.FullName),
                failed ? Flat(result.Message) : "", failed ? Flat(result.StackTrace) : ""));
        }

        public void RunFinished(ITestResultAdaptor result)
        {
            EditorApplication.update -= Tick;
            api.UnregisterCallbacks(this);
            var text = new StringBuilder();
            text.Append("#seconds\t").Append(clock.Elapsed.TotalSeconds.ToString("F1", CultureInfo.InvariantCulture)).Append('\n');
            text.Append("#ticks\t").Append(ticks.Count).Append('\t').Append(ticks.Sum().ToString("F1", CultureInfo.InvariantCulture)).Append('\t')
                .Append((ticks.Count > 0 ? ticks.Max() : 0).ToString("F2", CultureInfo.InvariantCulture)).Append('\n');
            foreach (var row in rows)
            {
                text.Append(row).Append('\n');
            }
            File.WriteAllText(outPath + ".part", text.ToString());
            File.Move(outPath + ".part", outPath); // 다 쓴 파일만 보이게
        }

        private void Tick()
        {
            var now = clock.Elapsed.TotalSeconds;
            if (lastTick >= 0)
            {
                ticks.Add(now - lastTick);
            }
            lastTick = now;
        }

        private static string Flat(string value) =>
            (value ?? "").Replace("\r", "").Replace("\n", " ⏎ ").Replace("\t", " ");
    }
}
