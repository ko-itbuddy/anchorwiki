package bookshop;

import org.springframework.jdbc.core.JdbcTemplate;

public class OrderStore {

    private final JdbcTemplate jdbc;

    public OrderStore(JdbcTemplate jdbc) {
        this.jdbc = jdbc;
    }

    public void save(long bookId) {
        jdbc.update("INSERT INTO orders (book_id) VALUES (?)", bookId);
    }
}
