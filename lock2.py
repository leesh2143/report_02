import pg8000
import threading
import time

# --------------------------------------------------------------------------
# 1. DB 설정 (사용자 설정에 맞게 변경해주세요!)
# --------------------------------------------------------------------------
DB_CONFIG = {
    "database": "postgres",
    "user": "postgres",  # <<< 사용자 이름으로 변경하세요
    "password": "1234",  # <<< 비밀번호로 변경하세요
    "host": "10.254.0.59",
    "port": 7433
}


# --------------------------------------------------------------------------
# 2. 유틸리티 함수
# --------------------------------------------------------------------------

def get_db_connection(isolation_level="READ COMMITTED"):
    """DB 연결을 설정합니다."""
    conn = None
    try:
        conn = pg8000.connect(**DB_CONFIG)
        # 트랜잭션 격리 수준 설정
        level_map = {"READ UNCOMMITTED": "READ COMMITTED", "READ COMMITTED": "READ COMMITTED",
                     "REPEATABLE READ": "REPEATABLE READ", "SERIALIZABLE": "SERIALIZABLE"}
        level_str = level_map.get(isolation_level, "READ COMMITTED")
        with conn.cursor() as cur:
            cur.execute(f"SET TRANSACTION ISOLATION LEVEL {level_str}")
        return conn
    except Exception as e:
        print(f"!!! DB 연결 오류: {e}")
        if conn: conn.close()
        return None


def execute_query(conn, query):
    """쿼리를 실행하고 결과를 반환합니다."""
    if conn is None:
        return None
    try:
        with conn.cursor() as cur:
            cur.execute(query)
            # DML/DDL 쿼리 또는 결과가 없는 SELECT는 None 반환
            return cur.fetchall() if cur.description else None
    except Exception as e:
        # 락 대기 시간 초과 등 오류 발생 시 트랜잭션을 롤백하고 오류를 출력
        print(f"!!! 쿼리 실행 중 오류 발생: {e} | 쿼리: {query[:50]}...")
        conn.rollback()
        return f"ERROR: {e}"


def setup_db(description):
    """테이블 초기화 및 기본 데이터 삽입 (id 1, 2, 3)."""
    conn = None
    try:
        conn = get_db_connection()
        if conn is None: return

        execute_query(conn, "DROP TABLE IF EXISTS products;")
        execute_query(conn, "CREATE TABLE products (id INT PRIMARY KEY, name VARCHAR(100), price INT);")
        execute_query(conn, "INSERT INTO products (id, name, price) VALUES (1, 'Product A', 100);")
        execute_query(conn, "INSERT INTO products (id, name, price) VALUES (2, 'Product B', 200);")
        execute_query(conn, "INSERT INTO products (id, name, price) VALUES (3, 'Product C', 300);")
        conn.commit()
        print(f"\n--- {description} ---")
        print(f"[DB SETUP] 'products' 테이블이 id 1, 2, 3으로 초기화되었습니다.")
    except Exception as e:
        print(f"!!! DB 설정 오류: {e}")
    finally:
        if conn: conn.close()


# --------------------------------------------------------------------------
# 3. 동시성 테스트 트랜잭션 함수
# --------------------------------------------------------------------------

def transaction_update(conn, update_id, sleep_time, use_row_lock=False):
    """
    행 업데이트 트랜잭션. 필요 시 행 단위 락을 명시적으로 사용합니다.
    """
    try:
        if use_row_lock:
            # ✅ 수정 완료: 올바른 SELECT ... FOR UPDATE 구문
            # T1은 행 1, T2는 행 2에 명시적인 락을 겁니다. (충돌 없음)
            execute_query(conn, f"SELECT * FROM products WHERE id = {update_id} FOR UPDATE")

        # 업데이트 수행 (모든 시나리오에서 동일하게 실행)
        execute_query(conn, f"UPDATE products SET price = price + 1000 WHERE id = {update_id};")

        # 작업 지연 (병렬 처리 시 경합/동시성 관찰을 위한 핵심 부분)
        time.sleep(sleep_time)

        conn.commit()
        return True
    except Exception as e:
        conn.rollback()
        # print(f"[T] ID {update_id} 트랜잭션 실패: {e}") # 오류 발생 시 execute_query에서 출력
        return False
    finally:
        conn.close()


def transaction_table_lock(conn, sleep_time):
    """
    테이블 전체에 강력한 락을 걸고 유지하는 트랜잭션.
    """
    try:
        # 테이블 전체에 강력한 락을 겁니다. (ACCESS EXCLUSIVE: 다른 모든 접근 차단)
        execute_query(conn, "LOCK TABLE products IN ACCESS EXCLUSIVE MODE;")
        print("[T1_LOCK] 테이블 전체에 **ACCESS EXCLUSIVE 락** 설정됨.")

        # 작업 지연
        time.sleep(sleep_time)

        conn.commit()
        print("[T1_LOCK] 테이블 락이 해제되고 트랜잭션 **COMMIT**.")
        return True
    except Exception as e:
        conn.rollback()
        print(f"[T1_LOCK] 트랜잭션 실패: {e}")
        return False
    finally:
        conn.close()


# --------------------------------------------------------------------------
# 4. 시나리오 실행 및 성능 측정
# --------------------------------------------------------------------------

def run_scenario(scenario_name, target_function_t1, target_function_t2):
    start_time = time.time()

    t1 = threading.Thread(target=target_function_t1)
    t2 = threading.Thread(target=target_function_t2)

    t1.start()
    t2.start()

    t1.join()
    t2.join()

    end_time = time.time()
    total_time = end_time - start_time

    print(f"[{scenario_name}] 총 소요 시간: {total_time:.2f} 초")
    return total_time


# --------------------------------------------------------------------------
# 5. 메인 함수
# --------------------------------------------------------------------------

def main_lock_comparison():
    print("--- 락(Lock) 방식에 따른 동시성 및 성능 비교 테스트 시작 ---\n")

    # A. 시나리오 1: 기준선 (명시적 락 없음 - 행이 다름)
    def scenario_a_t1():
        conn = get_db_connection()
        transaction_update(conn, update_id=1, sleep_time=0.5, use_row_lock=False)  # 행 1 업데이트

    def scenario_a_t2():
        conn = get_db_connection()
        transaction_update(conn, update_id=2, sleep_time=0.5, use_row_lock=False)  # 행 2 업데이트

    setup_db("A. 기준선: 명시적 락 없이 서로 다른 행 업데이트")
    run_scenario("A. BASELINE", scenario_a_t1, scenario_a_t2)
    print("\n------------------------------------------------------------")

    # B. 시나리오 2: 테이블 락 (ACCESS EXCLUSIVE)
    def scenario_b_t1():
        conn = get_db_connection()
        # T1이 테이블 전체에 락을 걸고 2초간 유지합니다.
        transaction_table_lock(conn, sleep_time=2.0)

    def scenario_b_t2():
        # T1이 락을 걸 시간을 벌기 위해 잠시 기다립니다.
        time.sleep(0.5)
        conn = get_db_connection()
        # T2는 UPDATE 쿼리를 시도하고 T1의 락이 해제될 때까지 대기합니다.
        transaction_update(conn, update_id=2, sleep_time=0.0, use_row_lock=False)

    setup_db("B. 테이블 락: T1이 테이블에 락을 건 후 T2가 접근 시도")
    run_scenario("B. TABLE LOCK", scenario_b_t1, scenario_b_t2)
    print("\n------------------------------------------------------------")

    # C. 시나리오 3: 행 단위 락 (FOR UPDATE - 행이 다름)
    def scenario_c_t1():
        conn = get_db_connection()
        # T1은 행 1에 명시적 행 락을 겁니다. (use_row_lock=True)
        transaction_update(conn, update_id=1, sleep_time=0.5, use_row_lock=True)

    def scenario_c_t2():
        conn = get_db_connection()
        # T2는 행 2에 명시적 행 락을 겁니다. (use_row_lock=True)
        transaction_update(conn, update_id=2, sleep_time=0.5, use_row_lock=True)

    setup_db("C. 행 단위 락: 서로 다른 행에 FOR UPDATE 락 설정")
    run_scenario("C. ROW LOCK", scenario_c_t1, scenario_c_t2)
    print("\n------------------------------------------------------------")

    print("--- 모든 시나리오 테스트 완료 ---\n")


if __name__ == '__main__':
    main_lock_comparison()