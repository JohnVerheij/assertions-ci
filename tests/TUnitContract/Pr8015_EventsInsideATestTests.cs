using System.Collections.Concurrent;

namespace TUnitContract;

// Upstream #8015: a test can add a handler to its own events from inside the test,
// TestContext.Current.Events.OnTestEnd?.Add(...). The getter gave null there, so nothing was added and nothing ran. The
// handler runs for the test that added it only. Runtime: the observer runs after both tests have ended.
internal sealed class Pr8015_EventsInsideATestTests
{
    private static readonly ConcurrentQueue<string> Ended = new();

    [Test]
    public async Task Adds_A_Handler()
    {
        var events = TestContext.Current!.Events;

        await Assert.That(events.OnTestEnd).IsNotNull();
        events.OnTestEnd?.Add((_, ended) =>
        {
            Ended.Enqueue($"{nameof(Adds_A_Handler)}: {ended.Execution.Result?.State}");
            return default;
        }, 0);
    }

    [Test]
    [DependsOn(nameof(Adds_A_Handler))]
    public async Task Adds_No_Handler()
    {
        await Assert.That(TestContext.Current).IsNotNull();
    }

    [Test]
    [DependsOn(nameof(Adds_No_Handler))]
    public async Task The_Handler_Ran_For_The_Test_That_Added_It_Only()
    {
        await Assert.That(string.Join(", ", Ended)).IsEqualTo("Adds_A_Handler: Passed");
    }
}
