package bookshop;

import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

@RestController
@RequestMapping("/api/orders")
public class OrderController {

    private final OrderStore orders;

    public OrderController(OrderStore orders) {
        this.orders = orders;
    }

    @PostMapping
    public void create(@RequestBody long bookId) {
        orders.save(bookId);
    }
}
