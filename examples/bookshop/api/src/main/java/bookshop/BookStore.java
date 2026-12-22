package bookshop;

import org.springframework.jdbc.core.JdbcTemplate;

public class BookStore {

    private final JdbcTemplate jdbc;

    public BookStore(JdbcTemplate jdbc) {
        this.jdbc = jdbc;
    }

    public String findTitle(long id) {
        return jdbc.queryForObject("SELECT title FROM books WHERE id = ?", String.class, id);
    }
}
