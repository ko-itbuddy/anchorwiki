package org.springframework.web.bind.annotation;

/** Written for AnchorWiki: only what the map asks about. */
public @interface RestController {
  String value() default "";
}
