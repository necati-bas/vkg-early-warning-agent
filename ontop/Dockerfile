# Ontop does not ship JDBC drivers; add the PostgreSQL driver to the official image.
FROM ontop/ontop:5.5.0
# --chmod also applies to the jdbc/ directory that ADD creates, so it needs the
# execute bit (755); with 644 the non-root "ontop" user cannot enter the directory.
ADD --chmod=755 https://repo1.maven.org/maven2/org/postgresql/postgresql/42.7.15/postgresql-42.7.15.jar /opt/ontop/jdbc/postgresql-42.7.15.jar
