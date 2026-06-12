// Constraints + indexes for the DW knowledge graph. Idempotent (IF NOT EXISTS).
CREATE CONSTRAINT layer_name IF NOT EXISTS  FOR (l:Layer)  REQUIRE l.name IS UNIQUE;
CREATE CONSTRAINT table_name IF NOT EXISTS  FOR (t:Table)  REQUIRE t.name IS UNIQUE;
CREATE CONSTRAINT column_id  IF NOT EXISTS  FOR (c:Column) REQUIRE c.id   IS UNIQUE;

// Users look columns up by bare name across tables.
CREATE INDEX column_name IF NOT EXISTS FOR (c:Column) ON (c.name);
CREATE INDEX table_layer IF NOT EXISTS FOR (t:Table)  ON (t.layer);
