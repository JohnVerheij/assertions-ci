namespace TUnitContract;

// Upstream #7805: a lambda or method group that returns Task<T> of a non-nullable T, passed straight to Assert.That,
// no longer warns CS8619 (the lambda's result) or CS8621 (a method group, or a lambda with an explicit return type):
// the assertion only reads the result. The delegate overloads keep taking Func<Task<T?>>, so IsNotNull on a nullable
// result still gives a non-nullable value. Compile time (the project treats warnings as errors), plus runtime.
internal sealed class Pr7805_AsyncDelegateNullabilityTests
{
    [Test]
    public async Task Lambda_Returning_A_Task_Of_A_NonNullable_Result_Compiles()
    {
        await Assert.That(() => GetNameAsync()).IsEqualTo("name");
    }

    [Test]
    public async Task Async_Lambda_Compiles()
    {
        await Assert.That(async () => await GetNameAsync()).IsEqualTo("name");
    }

    [Test]
    public async Task Method_Group_Compiles()
    {
        await Assert.That(GetNameAsync).IsEqualTo("name");
    }

    [Test]
    public async Task Lambda_With_An_Explicit_Return_Type_Compiles()
    {
        await Assert.That(Task<string> () => GetNameAsync()).IsEqualTo("name");
    }

    [Test]
    public async Task IsNotNull_On_A_Nullable_Result_Still_Gives_A_NonNullable_Value()
    {
        string value = await Assert.That(() => GetMaybeNameAsync()).IsNotNull();

        await Assert.That(value).IsEqualTo("name");
    }

    private static Task<string> GetNameAsync() => Task.FromResult("name");

    private static Task<string?> GetMaybeNameAsync() => Task.FromResult<string?>("name");
}
