package org.springframework.stereotype;

/** Written for Gungye Wiki: only what the map asks about. */
public @interface Controller {
  String value() default "";
}
