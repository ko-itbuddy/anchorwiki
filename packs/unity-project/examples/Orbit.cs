using UnityEngine;

public sealed class Orbit : MonoBehaviour
{
    public void Advance()
    {
        transform.Rotate(0, 2, 0);
    }
}
