package demo;

@RestController
@RequestMapping("/shop/orders")
public class OrderController {

    private static final String HELP = "@GetMapping(\"/in/a/string\")";

    // @GetMapping("/commented")
    /* @PostMapping("/also-commented") */

    @GetMapping
    public List<Order> list() { return null; }

    @GetMapping("/{orderId}")
    public Order show(@PathVariable("orderId") long orderId) { return null; }

    @PostMapping(value = {""})
    public Order create(@RequestBody Order order) { return null; }

    @RequestMapping(path = "/{id}", method = {RequestMethod.DELETE})
    public void cancel(@PathVariable long id) { }

    @RequestMapping(value = "/search", method = RequestMethod.POST)
    public List<Order> search() { return null; }

    @GetMapping(Paths.EXPORT)
    public void export() { }
}
