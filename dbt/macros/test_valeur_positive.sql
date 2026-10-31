{#
  Test générique : la colonne ne contient que des valeurs strictement positives
  (les NULL sont ignorés, c'est le rôle de `not_null`). Échoue si une ligne sort.
  Usage dans un YAML : `data_tests: [valeur_positive]`.
#}
{% test valeur_positive(model, column_name) %}
    select {{ column_name }}
    from {{ model }}
    where {{ column_name }} is not null
      and {{ column_name }} <= 0
{% endtest %}
