package org.springframework.web.bind.annotation;

/** Written for Gungye Wiki: only what the map asks about. */
public @interface RestController {
  String value() default "";
}
