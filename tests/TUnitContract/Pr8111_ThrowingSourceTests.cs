using TUnit.Assertions.Exceptions;

namespace TUnitContract;

// Upstream #8111: IsBetween(...), IsEqualTo(...) on a string and EqualsExact(...) on a DateTime fail when the delegate
// they check threw. They compared the default value it left, so a range with 0 in it or an expected null passed. The
// failure keeps the exception, also when it comes out of an .And or .Or chain, or of .Or.Member(...). Runtime.
internal sealed class Pr8111_ThrowingSourceTests
{
    private static readonly string? Nothing = null;

    [Test]
    public async Task The_Default_Value_Of_A_Delegate_That_Threw_Does_Not_Pass()
    {
        await FailsWithTheException(async () => await Assert.That(ThrowsAsync<int>).IsBetween(0, 100));
        await FailsWithTheException(async () => await Assert.That(ThrowsAsync<string?>).IsEqualTo(Nothing));
        await FailsWithTheException(async () => await Assert.That(ThrowsAsync<string?>).IsEqualTo("").WithNullAndEmptyEquality());
        await FailsWithTheException(async () => await Assert.That(ThrowsAsync<DateTime>).EqualsExact(default));
    }

    [Test]
    public async Task Another_Expected_Value_Names_The_Exception()
    {
        await FailsWithTheException(async () => await Assert.That(ThrowsAsync<int>).IsBetween(1, 100));
        await FailsWithTheException(async () => await Assert.That(ThrowsAsync<string?>).IsEqualTo("ready"));
    }

    [Test]
    public async Task A_Chain_Keeps_The_Exception()
    {
        await FailsWithTheException(async () => await Assert.That(ThrowsAsync<int>).IsEqualTo(1).Or.IsEqualTo(2));
        await FailsWithTheException(async () => await Assert.That(ThrowsAsync<int>).IsEqualTo(1).Or.Member(x => x.ToString(), text => text.IsEqualTo("a")));
        await FailsWithTheException(async () =>
        {
            using (Assert.Multiple())
            {
                await Assert.That(ThrowsAsync<int>).IsEqualTo(1).And.IsEqualTo(2);
            }
        });
    }

    [Test]
    public async Task A_Delegate_That_Returns_The_Default_Value_Still_Passes()
    {
        await Assert.That(() => Task.FromResult(0)).IsBetween(0, 100);
        await Assert.That(() => Task.FromResult<string?>(null)).IsEqualTo(Nothing);
        await Assert.That(() => Task.FromResult(default(DateTime))).EqualsExact(default);
    }

    private static async Task FailsWithTheException(Func<Task> assertion)
    {
        var failure = await Assert.That(assertion).Throws<AssertionException>();

        await Assert.That(failure!.InnerException).IsTypeOf<InvalidOperationException>();
    }

    private static async Task<T> ThrowsAsync<T>()
    {
        await Task.Yield();
        throw new InvalidOperationException("no connection");
    }
}
