package org.springframework.stereotype;

/** Written for AnchorWiki: only what the map asks about. */
public @interface Controller {
  String value() default "";
}
