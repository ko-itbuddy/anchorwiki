package demo;

@RestController
public class HealthController {
    @GetMapping("/health")
    public String health() { return "ok"; }
}
