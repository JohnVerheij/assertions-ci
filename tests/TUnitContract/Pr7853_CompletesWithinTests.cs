using System.Diagnostics;
using TUnit.Assertions.Exceptions;

namespace TUnitContract;

// Upstream #7853: CompletesWithin on a Task<T> and on a function returning Task<T> (also Task<IEnumerable<T>>) gives
// the result when awaited, as on TUnit 0.67.19 before the 0.70.0 rewrite dropped it; a canceled task or action is
// reported as canceled, not as too slow; a function that blocks past the limit fails, and work that faults after the
// limit is the inner exception; a limit under a millisecond passes only work that is already complete; the failure
// names the assertion; and a passing call stops its timer. Compile time (the typed locals), plus runtime.
internal sealed class Pr7853_CompletesWithinTests
{
    private static readonly int[] Items = [1, 2, 3];

    [Test]
    public async Task Task_Of_T_Gives_The_Result()
    {
        int result = await Assert.That(AnswerAsync()).CompletesWithin(TimeSpan.FromSeconds(10));

        await Assert.That(result).IsEqualTo(42);
    }

    [Test]
    public async Task Function_Returning_Task_Of_T_Gives_The_Result()
    {
        int result = await Assert.That(() => AnswerAsync()).CompletesWithin(TimeSpan.FromSeconds(10));

        await Assert.That(result).IsEqualTo(42);
    }

    [Test]
    public async Task Function_Returning_Task_Of_IEnumerable_Gives_The_Result()
    {
        var items = await Assert.That(async () => await ItemsAsync()).CompletesWithin(TimeSpan.FromSeconds(10));

        await Assert.That(items).IsEquivalentTo(Items);
    }

    [Test]
    public async Task Result_Can_Be_Checked_In_The_Chain()
    {
        await Assert.That(() => AnswerAsync()).CompletesWithin(TimeSpan.FromSeconds(10)).And.IsEqualTo(42);
    }

    [Test]
    public async Task A_Task_That_Never_Completes_Fails_In_Time()
    {
        var stopwatch = Stopwatch.StartNew();
        var neverCompletes = new TaskCompletionSource<int>().Task;

        await Assert.That(async () => await Assert.That(neverCompletes).CompletesWithin(TimeSpan.FromMilliseconds(250)))
            .Throws<AssertionException>()
            .WithMessageMatching(StringMatcher.AsRegex(@"Expected action to complete within 250 milliseconds\s+but it took too long to complete"));

        await Assert.That(stopwatch.Elapsed).IsLessThan(TimeSpan.FromSeconds(5));
    }

    [Test]
    public async Task A_Canceled_Task_Or_Action_Is_Reported_As_Canceled()
    {
        var canceled = Task.FromCanceled(new CancellationToken(canceled: true));
        var canceledWithAResult = Task.FromCanceled<int>(new CancellationToken(canceled: true));
        Action cancels = static () => throw new OperationCanceledException();

        await Assert.That(async () => await Assert.That(() => canceled).CompletesWithin(TimeSpan.FromSeconds(10)))
            .Throws<AssertionException>()
            .WithMessageContaining("but threw System.Threading.Tasks.TaskCanceledException");
        await Assert.That(async () => await Assert.That(canceledWithAResult).CompletesWithin(TimeSpan.FromSeconds(10)))
            .Throws<AssertionException>()
            .WithMessageContaining("but threw System.Threading.Tasks.TaskCanceledException");
        await Assert.That(async () => await Assert.That(cancels).CompletesWithin(TimeSpan.FromSeconds(10)))
            .Throws<AssertionException>()
            .WithMessageContaining("but threw System.OperationCanceledException");
    }

    [Test]
    public async Task A_Function_That_Blocks_Past_The_Limit_Fails_With_Its_Late_Fault_As_Inner_Exception()
    {
        Func<Task<int>> blocks = static () =>
        {
            Thread.Sleep(1000);
            return Task.FromResult(1);
        };
        Func<Task<int>> blocksThenFaults = static () =>
        {
            Thread.Sleep(1000);
            return Task.FromException<int>(new InvalidOperationException("boom"));
        };

        await Assert.That(async () => await Assert.That(blocks).CompletesWithin(TimeSpan.FromMilliseconds(50)))
            .Throws<AssertionException>()
            .WithMessageContaining("but it took too long to complete");
        var exception = await Assert.That(async () => await Assert.That(blocksThenFaults).CompletesWithin(TimeSpan.FromMilliseconds(50)))
            .Throws<AssertionException>()
            .WithMessageContaining("but it took too long to complete");

        await Assert.That(exception!.InnerException).IsTypeOf<InvalidOperationException>();
    }

    [Test]
    [Arguments(0L)]
    [Arguments(9_999L)]
    public async Task A_Limit_Under_A_Millisecond_Passes_Only_Work_That_Is_Already_Complete(long ticks)
    {
        var limit = TimeSpan.FromTicks(ticks);
        var pending = new TaskCompletionSource<int>().Task;

        await Assert.That(Task.FromResult(1)).CompletesWithin(limit);
        await Assert.That(() => Task.FromResult(1)).CompletesWithin(limit);
        await Assert.That(async () => await Assert.That(pending).CompletesWithin(limit))
            .Throws<AssertionException>()
            .WithMessageContaining("but it took too long to complete");
    }

    [Test]
    public async Task The_Failure_Names_The_Assertion()
    {
        var faulted = Task.FromException<int>(new InvalidOperationException("boom"));

        await Assert.That(async () => await Assert.That(faulted).CompletesWithin(TimeSpan.FromSeconds(10)))
            .Throws<AssertionException>()
            .WithMessageContaining("at Assert.That(faulted).CompletesWithin(TimeSpan.FromSeconds(10))");
    }

    [Test]
    [NotInParallel]
    public async Task A_Passing_Call_Stops_Its_Timer()
    {
        var before = Timer.ActiveCount;

        for (var i = 0; i < 100; i++)
        {
            await Assert.That(() => Task.CompletedTask).CompletesWithin(TimeSpan.FromHours(1));
            await Assert.That(() => AnswerAsync()).CompletesWithin(TimeSpan.FromHours(1));
        }

        // Each passing call used to leave its one-hour timer running (200 here). The test runs alone: timers of other
        // tests can only expire meanwhile, and the margin covers the runner's own.
        await Assert.That(Timer.ActiveCount - before).IsLessThan(50);
    }

    private static Task<int> AnswerAsync() => Task.FromResult(42);

    private static async Task<IEnumerable<int>> ItemsAsync()
    {
        await Task.Delay(1);
        return Items;
    }
}
